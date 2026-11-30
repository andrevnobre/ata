// Records the microphone and system audio (everything other apps play) into two
// separate WAV files: <folder>/mic.wav and <folder>/system.wav.
//
// System audio uses Core Audio process taps (macOS 14.2+): no virtual driver and
// no bot joining the call. Separate tracks give us "me" vs "others" for free.

import AVFoundation
import CoreAudio
import Foundation

public struct RecorderError: LocalizedError {
    public let message: String
    public var errorDescription: String? { message }
    init(_ message: String) { self.message = message }
}

func check(_ status: OSStatus, _ what: String) throws {
    if status != noErr { throw RecorderError("\(what) failed (OSStatus \(status))") }
}

public func getProperty<T>(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ initial: T) throws -> T {
    var address = AudioObjectPropertyAddress(
        mSelector: selector,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
    var value = initial
    var size = UInt32(MemoryLayout<T>.size)
    try check(AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value), "read property \(selector)")
    return value
}

// MARK: - System audio (process tap)

final class SystemRecorder {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var aggregateID = AudioObjectID(kAudioObjectUnknown)
    private var procID: AudioDeviceIOProcID?
    private var file: AVAudioFile?
    private let queue = DispatchQueue(label: "ata.system", qos: .userInitiated)

    func start(url: URL) throws {
        do { try startUnsafe(url: url) } catch { stop(); throw error }
    }

    private func startUnsafe(url: URL) throws {
        // Global stereo tap of every process; nothing excluded.
        let desc = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        desc.uuid = UUID()
        desc.name = "ata"
        desc.isPrivate = true
        desc.muteBehavior = .unmuted
        try check(AudioHardwareCreateProcessTap(desc, &tapID),
                  "Creating the system audio tap (is 'System Audio Recording' allowed?)")

        let outputDevice: AudioObjectID = try getProperty(
            AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultSystemOutputDevice,
            AudioObjectID(kAudioObjectUnknown))
        let outputUID: CFString = try getProperty(outputDevice, kAudioDevicePropertyDeviceUID, "" as CFString)

        let aggregate: [String: Any] = [
            kAudioAggregateDeviceNameKey: "ata-tap",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: outputUID as String,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outputUID as String]],
            kAudioAggregateDeviceTapListKey: [[
                kAudioSubTapDriftCompensationKey: true,
                kAudioSubTapUIDKey: desc.uuid.uuidString,
            ]],
        ]
        try check(AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &aggregateID),
                  "AudioHardwareCreateAggregateDevice")

        var asbd: AudioStreamBasicDescription = try getProperty(
            tapID, kAudioTapPropertyFormat, AudioStreamBasicDescription())
        guard let format = AVAudioFormat(streamDescription: &asbd) else {
            throw RecorderError("unsupported system audio format")
        }
        file = try AVAudioFile(forWriting: url, settings: format.settings,
                               commonFormat: .pcmFormatFloat32, interleaved: format.isInterleaved)

        try check(AudioDeviceCreateIOProcIDWithBlock(&procID, aggregateID, queue) { [weak self] _, input, _, _, _ in
            guard let self, let file = self.file,
                  let buffer = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil)
            else { return }
            try? file.write(from: buffer)
        }, "AudioDeviceCreateIOProcIDWithBlock")
        try check(AudioDeviceStart(aggregateID, procID), "AudioDeviceStart")
    }

    func stop() {
        if let procID {
            AudioDeviceStop(aggregateID, procID)
            AudioDeviceDestroyIOProcID(aggregateID, procID)
            self.procID = nil
        }
        if aggregateID != kAudioObjectUnknown {
            AudioHardwareDestroyAggregateDevice(aggregateID)
            aggregateID = AudioObjectID(kAudioObjectUnknown)
        }
        if tapID != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tapID)
            tapID = AudioObjectID(kAudioObjectUnknown)
        }
        queue.sync { file = nil }  // flushes and closes the WAV
    }
}

// MARK: - Microphone

final class MicRecorder {
    private let engine = AVAudioEngine()
    private var file: AVAudioFile?
    private let lock = NSLock()

    func start(url: URL) throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        if format.sampleRate == 0 { throw RecorderError("no microphone available (or permission denied)") }
        file = try AVAudioFile(forWriting: url, settings: format.settings,
                               commonFormat: .pcmFormatFloat32, interleaved: format.isInterleaved)
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { [weak self] buffer, _ in
            guard let self else { return }
            self.lock.lock(); defer { self.lock.unlock() }
            try? self.file?.write(from: buffer)
        }
        do { try engine.start() } catch { stop(); throw error }
    }

    func stop() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        lock.lock(); file = nil; lock.unlock()
    }
}

// MARK: - Public API

public final class MeetingRecorder {
    public let folder: URL
    public private(set) var startedAt: Date?
    private let system = SystemRecorder()
    private let mic = MicRecorder()

    public init(folder: URL) { self.folder = folder }

    /// Folder name format the processing pipeline expects (it parses the start time from it).
    public static func folderName(for date: Date = Date()) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd-HHmmss"
        return f.string(from: date)
    }

    public static func requestMicrophoneAccess() async -> Bool {
        await AVCaptureDevice.requestAccess(for: .audio)
    }

    public func start() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try system.start(url: folder.appendingPathComponent("system.wav"))
        do {
            try mic.start(url: folder.appendingPathComponent("mic.wav"))
        } catch {
            system.stop()
            throw error
        }
        startedAt = Date()
    }

    public func stop() {
        mic.stop()
        system.stop()
    }
}
