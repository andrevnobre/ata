// Runs the `ata process` pipeline (transcription, summary, note) for a recording
// folder, writing its output to a log file.

import Foundation

enum Paths {
    static let home = URL(fileURLWithPath: NSHomeDirectory())
    static var brain: URL {
        if let custom = ProcessInfo.processInfo.environment["ATA_BRAIN"] { return URL(fileURLWithPath: custom) }
        return home.appendingPathComponent("second-brain")
    }
    static var meetings: URL { brain.appendingPathComponent("reunioes") }
    static var recordings: URL { brain.appendingPathComponent(".ata/recordings") }
    static var logs: URL { brain.appendingPathComponent(".ata/logs") }

    /// Path of the `ata` script, baked into Info.plist by scripts/build-app.sh.
    static var script: String {
        Bundle.main.object(forInfoDictionaryKey: "AtaScript") as? String
            ?? home.appendingPathComponent(".local/bin/ata").path
    }
}

struct PipelineResult {
    let ok: Bool
    let title: String?
    let notePath: String?
    let log: URL
    /// The script succeeded but kept nothing (an empty recording started by mistake).
    var discarded: Bool { ok && notePath == nil }
}

enum Pipeline {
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
        var env = ProcessInfo.processInfo.environment
        // GUI apps get a minimal PATH; ffmpeg, whisper-cli and claude live in these.
        env["PATH"] = ["/opt/homebrew/bin", "/usr/local/bin", Paths.home.appendingPathComponent(".local/bin").path,
                       "/usr/bin", "/bin", "/usr/sbin", "/sbin"].joined(separator: ":")
        env["PYTHONUNBUFFERED"] = "1"
        process.environment = env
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
        return PipelineResult(ok: process.terminationStatus == 0 && title != nil, title: title, notePath: path, log: log)
    }
}
