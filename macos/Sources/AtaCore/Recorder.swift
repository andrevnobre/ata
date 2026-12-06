// Records the microphone and system audio (everything other apps play) into two
// separate WAV files: <folder>/mic.wav and <folder>/system.wav.
//
// System audio uses Core Audio process taps (macOS 14.2+): no virtual driver and
// no bot joining the call. Separate tracks give us "me" vs "others" for free.
//
// Meetings are long and devices change mid-call (AirPods connect, headphones get
// unplugged), which silently stops Core Audio / AVAudioEngine IO. A watchdog
// notices a track that stopped receiving audio, restarts capture on the current
// devices, and pads the gap with silence so both tracks stay aligned in time.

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

func log(_ message: String) {
    FileHandle.standardError.write("ata: \(message)\n".data(using: .utf8)!)
}

// MARK: - Track writer

/// Writes one track as 48 kHz 16-bit WAV, converting whatever format the device
/// delivers, and can pad silence up to wall-clock time after a dropout.
final class TrackWriter {
    static let sampleRate = 48_000.0

    private let format: AVAudioFormat  // processing format: float32, non-interleaved
    private var file: AVAudioFile?
    private var converter: AVAudioConverter?
    private var converterInput: AVAudioFormat?
    private var frames: AVAudioFramePosition = 0
    private var lastWrite = Date()
    private var lastSound: Date?  // last buffer louder than `soundLevel`
    private var soundTime: TimeInterval = 0  // total length of the buffers that were
    private let started = Date()
    /// Peak above which a buffer counts as sound, not silence (about -46 dBFS): speech
    /// and music clear it easily, the zeros a muted call sends don't.
    static let soundLevel: Float = 0.005
    private let lock = NSLock()

    init(url: URL, channels: AVAudioChannelCount) throws {
        format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Self.sampleRate,
                               channels: channels, interleaved: false)!
        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatLinearPCM,
            AVSampleRateKey: Self.sampleRate,
            AVNumberOfChannelsKey: channels,
            AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsFloatKey: false,
            AVLinearPCMIsBigEndianKey: false,
            AVLinearPCMIsNonInterleaved: false,
        ]
        file = try AVAudioFile(forWriting: url, settings: settings,
                               commonFormat: .pcmFormatFloat32, interleaved: false)
    }

    var secondsSinceLastWrite: TimeInterval {
        lock.lock(); defer { lock.unlock() }
        return Date().timeIntervalSince(lastWrite)
    }

    /// Seconds since this track last had sound, nil if it never had any.
    var secondsSinceSound: TimeInterval? {
        lock.lock(); defer { lock.unlock() }
        return lastSound.map { Date().timeIntervalSince($0) }
    }

    /// How much of the track had sound, in seconds: a notification ding isn't a call.
    var secondsOfSound: TimeInterval {
        lock.lock(); defer { lock.unlock() }
        return soundTime
    }

    /// Seconds from the start of the recording to the last sound, nil if none.
    var lastSoundOffset: TimeInterval? {
        lock.lock(); defer { lock.unlock() }
        return lastSound.map { $0.timeIntervalSince(started) }
    }

    func write(_ buffer: AVAudioPCMBuffer) {
        lock.lock(); defer { lock.unlock() }
        guard let file, buffer.frameLength > 0 else { return }
        var output = buffer
        if buffer.format != format {
            if converterInput != buffer.format {
                converter = AVAudioConverter(from: buffer.format, to: format)
                converterInput = buffer.format
            }
            let ratio = format.sampleRate / buffer.format.sampleRate
            guard let converter,
                  let converted = AVAudioPCMBuffer(
                      pcmFormat: format, frameCapacity: AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 64)
            else { return }
            var fed = false
            var error: NSError?
            converter.convert(to: converted, error: &error) { _, status in
                if fed { status.pointee = .noDataNow; return nil }
                fed = true
                status.pointee = .haveData
                return buffer
            }
            if error != nil { return }
            output = converted
        }
        try? file.write(from: output)
        frames += AVAudioFramePosition(output.frameLength)
        lastWrite = Date()
        if let data = output.floatChannelData {
            let n = Int(output.frameLength)
            loud: for ch in 0..<Int(output.format.channelCount) {
                var i = 0
                while i < n {
                    if abs(data[ch][i]) > Self.soundLevel {
                        lastSound = lastWrite
                        soundTime += Double(n) / output.format.sampleRate
                        break loud
                    }
                    i += 4
                }
            }
        }
    }

    /// Writes silence so the track's length matches the time since recording started.
    func padToNow() {
        lock.lock(); defer { lock.unlock() }
        guard let file else { return }
        var missing = AVAudioFramePosition(Date().timeIntervalSince(started) * Self.sampleRate) - frames
        guard missing > AVAudioFramePosition(Self.sampleRate / 10) else { return }
        log("padding \(String(format: "%.1f", Double(missing) / Self.sampleRate))s of silence after a dropout")
        while missing > 0 {
            let chunk = AVAudioFrameCount(min(missing, AVAudioFramePosition(Self.sampleRate)))
            guard let silence = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: chunk) else { return }
            silence.frameLength = chunk
            for ch in 0..<Int(format.channelCount) {
                memset(silence.floatChannelData![ch], 0, Int(chunk) * MemoryLayout<Float>.size)
            }
            try? file.write(from: silence)
            frames += AVAudioFramePosition(chunk)
            missing -= AVAudioFramePosition(chunk)
        }
        lastWrite = Date()
    }

    func close() {
        lock.lock(); file = nil; lock.unlock()
    }
}

// MARK: - System audio (process tap)

final class SystemRecorder {
    private var tapID = AudioObjectID(kAudioObjectUnknown)
    private var tapUUID = UUID()
    private var aggregateID = AudioObjectID(kAudioObjectUnknown)
    private var procID: AudioDeviceIOProcID?
    private(set) var writer: TrackWriter?
    private let ioQueue = DispatchQueue(label: "ata.system.io", qos: .userInitiated)
    /// What the capture was set up for; if either changes mid-call, it's set up again.
    private var outputDevice = AudioObjectID(kAudioObjectUnknown)
    private var sampleRate: Float64 = 0

    func start(url: URL) throws {
        do {
            writer = try TrackWriter(url: url, channels: 2)
            try createTap()
            try startDevice()
        } catch {
            stop()
            throw error
        }
    }

    /// Global stereo tap of every process; nothing excluded. Its format is fixed when
    /// it's created, so after the output changes it has to be created again.
    private func createTap() throws {
        tapUUID = UUID()
        let desc = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        desc.uuid = tapUUID
        desc.name = "ata"
        desc.isPrivate = true
        desc.muteBehavior = .unmuted
        try check(AudioHardwareCreateProcessTap(desc, &tapID),
                  "Creating the system audio tap (is 'System Audio Recording' allowed?)")
    }

    private func destroyTap() {
        if tapID != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tapID)
            tapID = AudioObjectID(kAudioObjectUnknown)
        }
    }

    /// Aggregate device = current default output (as clock) + our tap.
    private func startDevice() throws {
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
                kAudioSubTapUIDKey: tapUUID.uuidString,
            ]],
        ]
        try check(AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &aggregateID),
                  "AudioHardwareCreateAggregateDevice")

        var asbd: AudioStreamBasicDescription = try getProperty(
            tapID, kAudioTapPropertyFormat, AudioStreamBasicDescription())
        // The IO runs at the rate of the device that clocks the aggregate, which isn't
        // always the tap's: Bluetooth headsets drop to 16–24 kHz in a call, and some
        // apps switch the output to 44.1 kHz. Labeling those samples with the tap's
        // rate plays the other people back faster or slower, at another pitch.
        let rate: Float64 = (try? getProperty(aggregateID, kAudioDevicePropertyNominalSampleRate, Float64(0))) ?? 0
        if rate > 0 && rate != asbd.mSampleRate {
            log("system audio: tap says \(Int(asbd.mSampleRate)) Hz, device runs at \(Int(rate)) Hz; using the device's")
            asbd.mSampleRate = rate
        }
        self.outputDevice = outputDevice
        self.sampleRate = asbd.mSampleRate
        guard let format = AVAudioFormat(streamDescription: &asbd) else {
            throw RecorderError("unsupported system audio format")
        }
        let writer = self.writer
        try check(AudioDeviceCreateIOProcIDWithBlock(&procID, aggregateID, ioQueue) { _, input, _, _, _ in
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil)
            else { return }
            writer?.write(buffer)
        }, "AudioDeviceCreateIOProcIDWithBlock")
        try check(AudioDeviceStart(aggregateID, procID), "AudioDeviceStart")
    }

    private func stopDevice() {
        if let procID {
            AudioDeviceStop(aggregateID, procID)
            AudioDeviceDestroyIOProcID(aggregateID, procID)
            self.procID = nil
        }
        if aggregateID != kAudioObjectUnknown {
            AudioHardwareDestroyAggregateDevice(aggregateID)
            aggregateID = AudioObjectID(kAudioObjectUnknown)
        }
    }

    /// True when the output device or its sample rate changed since capture started
    /// (AirPods connected, a headset switched to call mode…): time to set it up again.
    var formatChanged: Bool {
        guard aggregateID != kAudioObjectUnknown else { return false }
        let current: AudioObjectID? = try? getProperty(
            AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultSystemOutputDevice,
            AudioObjectID(kAudioObjectUnknown))
        if let current, current != kAudioObjectUnknown, current != outputDevice { return true }
        let rate: Float64 = (try? getProperty(aggregateID, kAudioDevicePropertyNominalSampleRate, Float64(0))) ?? 0
        return rate > 0 && rate != sampleRate
    }

    /// Called by the watchdog when no audio arrived for a while (e.g. the output device went away).
    func restart() {
        log("system audio stalled or its device changed; restarting on the current output device")
        stopDevice()
        destroyTap()
        writer?.padToNow()
        do {
            try createTap()
            try startDevice()
        } catch { log("system audio restart failed: \(error.localizedDescription)") }
    }

    func stop() {
        stopDevice()
        destroyTap()
        writer?.close()
    }
}

// MARK: - Microphone

final class MicRecorder {
    private var engine = AVAudioEngine()
    private var observer: NSObjectProtocol?
    private(set) var writer: TrackWriter?
    /// Set by MeetingRecorder so a device change triggers a restart on its control queue.
    var onConfigurationChange: (() -> Void)?

    func start(url: URL) throws {
        writer = try TrackWriter(url: url, channels: 1)
        try startEngine()
    }

    private func startEngine() throws {
        engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        if format.sampleRate == 0 { throw RecorderError("no microphone available (or permission denied)") }
        let writer = self.writer
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { buffer, _ in writer?.write(buffer) }
        observer = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil
        ) { [weak self] _ in self?.onConfigurationChange?() }
        engine.prepare()
        try engine.start()
    }

    private func stopEngine() {
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = nil
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
    }

    func restart() {
        log("microphone changed or stalled; restarting on the current input device")
        stopEngine()
        writer?.padToNow()
        do { try startEngine() } catch { log("microphone restart failed: \(error.localizedDescription)") }
    }

    func stop() {
        stopEngine()
        writer?.close()
    }
}

// MARK: - Public API

public final class MeetingRecorder: @unchecked Sendable {  // state changes go through `control`
    public let folder: URL
    public private(set) var startedAt: Date?
    private let system = SystemRecorder()
    private let mic = MicRecorder()
    private let control = DispatchQueue(label: "ata.recorder.control")
    private var watchdog: DispatchSourceTimer?
    private var activity: NSObjectProtocol?

    /// Seconds without audio before a track is considered stalled. Both taps deliver
    /// buffers (zeros) even in silence, so a gap means IO actually stopped.
    private static let stallSeconds: TimeInterval = 3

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

    /// Seconds since the other people (system audio) were last heard; nil if they never were.
    /// A call that ended leaves this growing while the microphone keeps picking up the room.
    public var secondsSinceOthersHeard: TimeInterval? { system.writer?.secondsSinceSound }

    /// How long, in all, the other people (system audio) were heard.
    public var secondsOthersHeard: TimeInterval { system.writer?.secondsOfSound ?? 0 }

    /// Seconds from the start to when the other people were last heard, nil if never.
    public var othersLastHeardAt: TimeInterval? { system.writer?.lastSoundOffset }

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
        // A quiet hour-long call shouldn't let the Mac idle-sleep mid-recording.
        activity = ProcessInfo.processInfo.beginActivity(
            options: [.idleSystemSleepDisabled, .userInitiated], reason: "Recording a meeting")

        mic.onConfigurationChange = { [weak self] in
            // Let the new device settle before reopening it.
            self?.control.asyncAfter(deadline: .now() + 0.5) { self?.mic.restart() }
        }
        let timer = DispatchSource.makeTimerSource(queue: control)
        // Every second: a device that changed rate plays back wrong until it's caught.
        timer.schedule(deadline: .now() + 1, repeating: 1)
        timer.setEventHandler { [weak self] in
            guard let self else { return }
            if (self.system.writer?.secondsSinceLastWrite ?? 0) > Self.stallSeconds || self.system.formatChanged {
                self.system.restart()
            }
            if (self.mic.writer?.secondsSinceLastWrite ?? 0) > Self.stallSeconds { self.mic.restart() }
        }
        timer.resume()
        watchdog = timer
    }

    /// Stops capture and finalizes both WAV files. Blocks for up to `timeout`, so don't
    /// call it on the main thread.
    ///
    /// Core Audio can hang while a device is in flux (seen: AVAudioEngine.inputNode
    /// spinning forever in a microphone restart after the call ended). The teardown runs
    /// on the control queue behind such a restart; if it doesn't finish in time, the
    /// files are closed anyway, so the recording is still usable, and the stuck queue is
    /// left behind. Returns false in that case.
    @discardableResult
    public func stop(timeout: TimeInterval = 5) -> Bool {
        let done = DispatchSemaphore(value: 0)
        control.async { [self] in
            watchdog?.cancel()
            watchdog = nil
            mic.onConfigurationChange = nil
            mic.stop()
            system.stop()
            done.signal()
        }
        let finished = done.wait(timeout: .now() + timeout) == .success
        if !finished {
            log("audio teardown didn't finish in \(Int(timeout))s (Core Audio stuck); closing the files anyway")
            mic.writer?.close()
            system.writer?.close()
        }
        if let activity { ProcessInfo.processInfo.endActivity(activity) }
        activity = nil
        return finished
    }
}
