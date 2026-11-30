// Detects when another app (Zoom, Teams, a browser running Meet…) is using the
// microphone, via Core Audio's per-process objects (macOS 14.2+). Polls every 2s
// and only reports a change once it has been stable for two polls.

import AppKit
import AtaCore
import CoreAudio

final class MeetingDetector {
    /// Called on the main thread with the display names of the apps using the mic.
    var onChange: (([String]) -> Void)?

    private var timer: Timer?
    private var reported: [String] = []
    private var candidate: [String]?
    private let ownPID = ProcessInfo.processInfo.processIdentifier

    // System daemons that open the mic without it meaning a meeting.
    private let ignoredBundlePrefixes = [
        "com.apple.corespeechd", "com.apple.assistantd", "com.apple.siri",
        "com.apple.SpeechRecognitionCore", "com.apple.dictation",
    ]

    func start() {
        let timer = Timer(timeInterval: 2, repeats: true) { [weak self] _ in self?.poll() }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    private func poll() {
        let current = Self.appsUsingMicrophone(excluding: ownPID, ignoring: ignoredBundlePrefixes)
        if current == reported { candidate = nil; return }
        if current == candidate {
            reported = current
            candidate = nil
            onChange?(current)
        } else {
            candidate = current
        }
    }

    static func appsUsingMicrophone(excluding ownPID: pid_t, ignoring prefixes: [String]) -> [String] {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyProcessObjectList,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        let system = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr, size > 0 else { return [] }
        var objects = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &objects) == noErr else { return [] }

        var names = Set<String>()
        for object in objects {
            guard (try? getProperty(object, kAudioProcessPropertyIsRunningInput, UInt32(0))) == 1,
                  let pid = try? getProperty(object, kAudioProcessPropertyPID, pid_t(0)),
                  pid != ownPID
            else { continue }
            let bundleID = (try? getProperty(object, kAudioProcessPropertyBundleID, "" as CFString)) as String? ?? ""
            if prefixes.contains(where: { bundleID.hasPrefix($0) }) { continue }
            names.insert(displayName(pid: pid, bundleID: bundleID))
        }
        return names.sorted()
    }

    private static func displayName(pid: pid_t, bundleID: String) -> String {
        // Browser/Electron helpers ("Google Chrome Helper (Renderer)") → the app they belong to.
        let mainApp = NSWorkspace.shared.runningApplications.first {
            guard let id = $0.bundleIdentifier, !id.isEmpty else { return false }
            return bundleID == id || bundleID.hasPrefix(id + ".")
        }
        if let name = mainApp?.localizedName { return name }
        if let name = NSRunningApplication(processIdentifier: pid)?.localizedName {
            return name.replacingOccurrences(of: #" Helper.*$"#, with: "", options: .regularExpression)
        }
        if !bundleID.isEmpty { return bundleID }
        var buffer = [CChar](repeating: 0, count: 256)
        if proc_name(pid, &buffer, UInt32(buffer.count)) > 0 { return String(cString: buffer) }
        return "Outra app"
    }
}
