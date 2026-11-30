// ata-rec: command-line recorder. Records mic + system audio until Ctrl+C.
//
//   ata-rec <output-dir>   ->  <output-dir>/mic.wav, <output-dir>/system.wav

import AtaCore
import Foundation

setvbuf(stdout, nil, _IONBF, 0)

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write(("ata-rec: " + msg + "\n").data(using: .utf8)!)
    exit(1)
}

let args = CommandLine.arguments
guard args.count == 2 else { fail("usage: ata-rec <output-dir>") }
let recorder = MeetingRecorder(folder: URL(fileURLWithPath: args[1], isDirectory: true))

let semaphore = DispatchSemaphore(value: 0)
Task {
    if !(await MeetingRecorder.requestMicrophoneAccess()) {
        fail("microphone permission denied (System Settings > Privacy & Security > Microphone)")
    }
    semaphore.signal()
}
semaphore.wait()

do { try recorder.start() } catch { fail(error.localizedDescription) }
print("● recording (mic + system audio). Ctrl+C to stop.")

var sources: [DispatchSourceSignal] = []
for sig in [SIGINT, SIGTERM] {
    signal(sig, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
    source.setEventHandler {
        recorder.stop()
        let secs = Int(Date().timeIntervalSince(recorder.startedAt ?? Date()))
        print("\n■ stopped (\(secs / 60)m\(secs % 60)s)")
        exit(0)
    }
    source.resume()
    sources.append(source)
}

dispatchMain()
