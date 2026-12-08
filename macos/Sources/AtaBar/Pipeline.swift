// Runs the `ata process` pipeline (transcription, summary, note) for a recording
// folder, writing its output to a log file.

import Foundation

/// ~/.config/ata/env (KEY=VALUE lines), shared with the `ata` script. A GUI app
/// doesn't see the shell's environment, so this file is where settings live.
enum Config {
    static var values: [String: String] {
        let file = Paths.home.appendingPathComponent(".config/ata/env")
        var out: [String: String] = [:]
        for line in ((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n") {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            guard !trimmed.hasPrefix("#"), let eq = trimmed.firstIndex(of: "=") else { continue }
            let key = trimmed[..<eq].trimmingCharacters(in: .whitespaces)
            let value = trimmed[trimmed.index(after: eq)...].trimmingCharacters(in: CharacterSet(charactersIn: " \"'"))
            out[key] = value
        }
        return out
    }

    static func value(_ key: String) -> String? {
        ProcessInfo.processInfo.environment[key] ?? values[key]
    }
}

enum Paths {
    static let home = URL(fileURLWithPath: NSHomeDirectory())
    static var brain: URL {
        if let custom = Config.value("ATA_BRAIN"), !custom.isEmpty {
            return URL(fileURLWithPath: (custom as NSString).expandingTildeInPath)
        }
        return home.appendingPathComponent("second-brain")
    }
    static var meetings: URL { brain.appendingPathComponent("meetings") }
    static var recordings: URL { brain.appendingPathComponent(".ata/recordings") }
    static var logs: URL { brain.appendingPathComponent(".ata/logs") }

    /// Path of the `ata` script, baked into Info.plist by scripts/build-app.sh: the
    /// repo's bin/ata for a dev build, or "@bundle/…" inside Resources for a release.
    static var script: String {
        guard let value = Bundle.main.object(forInfoDictionaryKey: "AtaScript") as? String else {
            return home.appendingPathComponent(".local/bin/ata").path
        }
        if value.hasPrefix("@bundle/"), let resources = Bundle.main.resourceURL {
            return resources.appendingPathComponent(String(value.dropFirst(8))).path
        }
        return value
    }

    static var models: URL { home.appendingPathComponent(".local/share/ata/models") }

    /// Setup script shipped next to the `ata` script (scripts/setup-deps.sh).
    static var setupScript: URL {
        URL(fileURLWithPath: script).deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("scripts/setup-deps.sh")
    }
}

struct PipelineResult {
    let ok: Bool
    let title: String?
    let notePath: String?
    let log: URL
    /// Questions the meeting left in "Para rever" (voices without a name, people…).
    var review = 0
    /// The script succeeded but kept nothing (an empty recording started by mistake).
    var discarded: Bool { ok && notePath == nil }
}

enum Pipeline {
    /// GUI apps get a minimal PATH; ffmpeg, whisper-cli and claude live in these.
    static func environment() -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = ["/opt/homebrew/bin", "/usr/local/bin", Paths.home.appendingPathComponent(".local/bin").path,
                       "/usr/bin", "/bin", "/usr/sbin", "/sbin"].joined(separator: ":")
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"  // no __pycache__ inside a signed bundle
        return env
    }

    /// What's missing for recordings to be processed (empty when ready).
    static func missingDependencies() -> [String] {
        let dirs = ["/opt/homebrew/bin", "/usr/local/bin"]
        var missing: [String] = []
        for tool in ["ffmpeg", "whisper-cli"]
        where !dirs.contains(where: { FileManager.default.isExecutableFile(atPath: "\($0)/\(tool)") }) {
            missing.append(tool)
        }
        for model in ["ggml-large-v3-turbo-q5_0.bin", "ggml-silero-v5.1.2.bin"]
        where !FileManager.default.fileExists(atPath: Paths.models.appendingPathComponent(model).path) {
            missing.append(model)
        }
        return missing
    }

    /// Run `ata <args>` and wait; for short jobs like briefings. Call off the main thread.
    @discardableResult
    static func runAta(_ args: [String]) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: Paths.script)
        process.arguments = args
        process.environment = environment()
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        guard (try? process.run()) != nil else { return false }
        process.waitUntilExit()
        return process.terminationStatus == 0
    }

    /// Run `ata <args>` and wait, returning its output (stdout and stderr). Call off the main thread.
    static func runAtaOutput(_ args: [String]) -> (ok: Bool, output: String) {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: Paths.script)
        process.arguments = args
        process.environment = environment()
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        guard (try? process.run()) != nil else { return (false, "failed to start \(Paths.script)") }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()  // read before waiting: a full pipe blocks it
        process.waitUntilExit()
        return (process.terminationStatus == 0, String(data: data, encoding: .utf8) ?? "")
    }

    /// Blocking; call off the main thread.
    static func run(folder: URL, summary: Bool) -> PipelineResult {
        try? FileManager.default.createDirectory(at: Paths.logs, withIntermediateDirectories: true)
        let log = Paths.logs.appendingPathComponent(folder.lastPathComponent + ".log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        guard let handle = try? FileHandle(forWritingTo: log) else {
            return PipelineResult(ok: false, title: nil, notePath: nil, log: log)
        }
        defer { try? handle.close() }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: Paths.script)
        process.arguments = ["process", folder.path] + (summary ? [] : ["--no-summary"])
        process.environment = environment()
        process.standardOutput = handle
        process.standardError = handle

        do {
            try process.run()
            process.waitUntilExit()
        } catch {
            handle.write("failed to start \(Paths.script): \(error)\n".data(using: .utf8)!)
            return PipelineResult(ok: false, title: nil, notePath: nil, log: log)
        }

        // The script ends with "✓ <title>" followed by "  <note path>".
        let lines = ((try? String(contentsOf: log, encoding: .utf8)) ?? "")
            .split(separator: "\n").map(String.init)
        var title: String?, path: String?
        if let i = lines.lastIndex(where: { $0.hasPrefix("✓ ") }) {
            title = String(lines[i].dropFirst(2))
            if i + 1 < lines.count { path = lines[i + 1].trimmingCharacters(in: .whitespaces) }
        }
        // …and then, optionally, "  rever: N".
        let review = lines.last(where: { $0.trimmingCharacters(in: .whitespaces).hasPrefix("rever: ") })
            .flatMap { Int($0.trimmingCharacters(in: .whitespaces).dropFirst(7)) } ?? 0
        return PipelineResult(ok: process.terminationStatus == 0 && title != nil, title: title, notePath: path, log: log,
                              review: review)
    }
}
