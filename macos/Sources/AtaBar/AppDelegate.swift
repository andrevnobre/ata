import AppKit
import AtaCore
import ServiceManagement
import UserNotifications

private enum Notif {
    static let suggest = "SUGGEST"
    static let ended = "ENDED"
    static let done = "DONE"
    static let failed = "FAILED"
    static let briefing = "BRIEFING"
    static let recordAction = "RECORD"
    static let stopAction = "STOP"
    static let keepAction = "KEEP"
    static let briefingAction = "SHOW_BRIEFING"
    static let doneReview = "DONE_REVIEW"
    static let reviewAction = "REVIEW"
    static let weekly = "WEEKLY"
}

private enum Defaults {
    static let summary = "summary"
    static let suggest = "suggest"
    static let calendar = "calendar"
    static let weekly = "weekly"
    static let weeklyDone = "weeklyDone"  // the Monday of the last week prepared
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, UNUserNotificationCenterDelegate {
    private var statusItem: NSStatusItem!
    private let menu = NSMenu()
    private let detector = MeetingDetector()
    private let processingQueue = DispatchQueue(label: "ata.pipeline")
    private let brainWindow = BrainWindow()
    private let calendar = CalendarWatcher()

    private var recorder: MeetingRecorder?
    private var tick: Timer?
    private var inFlight = Set<String>()  // recording folders being processed
    private var micApps: [String] = []
    private var callSeenWhileRecording = false
    private var endedNotified = false
    private var keepRecording = false  // "Continuar a gravar": no automatic stop for this recording
    private var autoStopPending = false
    private var pendingCut: TimeInterval?  // where the warned-about meeting ended, for "Parar já"

    // A recording left running after the call turns into hours of the room (it happened:
    // 4 h and 16 h for a 20-minute call). The app warns, then stops by itself.
    private static let autoStopGrace: TimeInterval = 120  // between the warning and the stop
    private static let othersSilentLimit: TimeInterval = 10 * 60  // nobody heard on the call for this long
    private static let othersHeardMinimum: TimeInterval = 30  // …after they were heard at least this much
    private static let maxRecording: TimeInterval = 5 * 3600

    private var summaryEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Defaults.summary) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: Defaults.summary) }
    }
    private var suggestEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Defaults.suggest) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: Defaults.suggest) }
    }
    private var weeklyEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Defaults.weekly) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: Defaults.weekly) }
    }
    private var weeklyTimer: Timer?
    private var calendarEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Defaults.calendar) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: Defaults.calendar) }
    }

    // MARK: Lifecycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.autosaveName = "AtaStatusItem"  // remembers the position after ⌘-dragging it
        statusItem.menu = menu
        menu.delegate = self
        menu.autoenablesItems = false
        refreshStatus()
        installMainMenu()

        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.setNotificationCategories([
            UNNotificationCategory(identifier: Notif.suggest,
                                   actions: [UNNotificationAction(identifier: Notif.recordAction, title: L("Record"))],
                                   intentIdentifiers: []),
            UNNotificationCategory(identifier: Notif.ended,
                                   actions: [UNNotificationAction(identifier: Notif.stopAction, title: L("Stop now")),
                                             UNNotificationAction(identifier: Notif.keepAction, title: L("Keep recording"))],
                                   intentIdentifiers: []),
            UNNotificationCategory(identifier: Notif.doneReview,
                                   actions: [UNNotificationAction(identifier: Notif.reviewAction, title: L("Review"))],
                                   intentIdentifiers: []),
            UNNotificationCategory(identifier: Notif.briefing,
                                   actions: [UNNotificationAction(identifier: Notif.briefingAction, title: L("See briefing")),
                                             UNNotificationAction(identifier: Notif.recordAction, title: L("Record"))],
                                   intentIdentifiers: []),
        ])
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in }

        detector.onChange = { [weak self] apps in
            MainActor.assumeIsolated { self?.micAppsChanged(apps) }
        }
        detector.start()

        calendar.onUpcoming = { [weak self] meeting in self?.upcoming(meeting) }
        brainWindow.calendar = calendar
        if calendarEnabled { calendar.start() }

        weeklyTimer = Timer.scheduledTimer(withTimeInterval: 30 * 60, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.prepareWeeklyUpdate() }
        }

        migrateBrainIfNeeded()

        let missing = Pipeline.missingDependencies()
        if !missing.isEmpty {
            NSLog("ata: missing dependencies: %@", missing.joined(separator: ", "))
            notify(id: "setup", category: Notif.failed, title: L("Ata's setup isn't finished"),
                   body: L("Open Ata's menu → Finish setup… (local transcription and models)."))
        }
    }

    /// Runs the setup script in Terminal, where the user sees progress and Homebrew's prompts.
    private func runSetup() {
        let path = Paths.setupScript.path.replacingOccurrences(of: "'", with: "'\\''")
        let script = "tell application \"Terminal\"\nactivate\ndo script \"bash '\(path)'\"\nend tell"
        var error: NSDictionary?
        NSAppleScript(source: script)?.executeAndReturnError(&error)
        if error != nil {
            showAlert(L("Couldn't open Terminal"), L("Run in Terminal:") + "\n\nbash '\(Paths.setupScript.path)'")
        }
    }

    /// ata://record, ata://stop, ata://toggle, ata://process-pending (for Raycast, Shortcuts, scripts).
    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls where url.scheme == "ata" {
            switch url.host {
            case "record": startRecording()
            case "stop": stopRecording()
            case "toggle": recorder == nil ? startRecording() : stopRecording()
            case "process-pending": pendingRecordings().forEach { process(folder: $0) }
            case "open": brainWindow.show(route: url.fragment.map { "#" + $0 })
            default: NSLog("ata: unknown URL %@", url.absoluteString)
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        // Keep the audio; it shows up under "pending recordings" on next launch.
        recorder?.stop()
        brainWindow.stopServer()
    }

    /// Closing the window keeps the app running in the menu bar.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // MARK: Recording

    private func startRecording() {
        guard recorder == nil else { return }
        Task { @MainActor in
            guard await MeetingRecorder.requestMicrophoneAccess() else {
                showAlert(L("No access to the microphone"),
                          L("Turn Ata on in System Settings → Privacy & Security → Microphone."))
                return
            }
            let folder = Paths.recordings.appendingPathComponent(MeetingRecorder.folderName())
            let rec = MeetingRecorder(folder: folder)
            do {
                try rec.start()
            } catch {
                try? FileManager.default.removeItem(at: folder)
                showAlert(L("Couldn't record"),
                          error.localizedDescription + "\n\n"
                            + L("Check in System Settings → Privacy & Security that Ata has access to Microphone and System Audio Recording."))
                return
            }
            recorder = rec
            NSLog("ata: recording to %@", folder.path)
            if calendarEnabled, let meeting = calendar.current() {
                writeMeta(meeting, to: folder)
            }
            callSeenWhileRecording = !micApps.isEmpty
            endedNotified = false
            keepRecording = false
            autoStopPending = false
            pendingCut = nil
            UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.suggest])
            let timer = Timer(timeInterval: 1, repeats: true) { _ in  // the app delegate lives as long as the app
                MainActor.assumeIsolated { self.refreshStatus(); self.checkAutoStop() }
            }
            RunLoop.main.add(timer, forMode: .common)
            tick = timer
            refreshStatus()
        }
    }

    private func stopRecording() {
        guard let rec = recorder else { return }
        recorder = nil
        tick?.invalidate()
        tick = nil
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.ended])
        // Stopping can block on Core Audio; keep the menu bar responsive meanwhile.
        // In flight while it stops: shows the hourglass and keeps it out of "pending".
        let name = rec.folder.lastPathComponent
        inFlight.insert(name)
        refreshStatus()
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let clean = rec.stop()
            NSLog("ata: stopped recording %@%@", rec.folder.path, clean ? "" : " (Core Audio stuck; files closed anyway)")
            DispatchQueue.main.async { [weak self] in
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.inFlight.remove(name)
                    self.process(folder: rec.folder)
                }
            }
        }
    }

    private func process(folder: URL) {
        guard !inFlight.contains(folder.lastPathComponent) else { return }
        inFlight.insert(folder.lastPathComponent)
        refreshStatus()
        let summary = summaryEnabled
        processingQueue.async { [weak self] in
            let result = Pipeline.run(folder: folder, summary: summary)
            DispatchQueue.main.async { [weak self] in
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.inFlight.remove(folder.lastPathComponent)
                    self.refreshStatus()
                    self.notifyResult(result)
                }
            }
        }
    }

    /// The calendar event being recorded: the pipeline uses its title and invitees.
    private func writeMeta(_ meeting: CalendarMeeting, to folder: URL) {
        let meta: [String: Any] = [
            "title": meeting.title,
            "attendees": meeting.others.map { $0.name },
            "emails": meeting.others.compactMap { $0.email },
            // name and email together: the pipeline gives people pages their full name and email
            "guests": meeting.others.map { ["name": $0.name, "email": $0.email ?? ""] },
        ]
        if let data = try? JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted]) {
            try? data.write(to: folder.appendingPathComponent("meta.json"))
        }
    }

    // MARK: Weekly update

    /// Friday afternoon: write this week's "State of me" so it's waiting, not asked for.
    private func prepareWeeklyUpdate() {
        guard weeklyEnabled else { return }
        var cal = Calendar(identifier: .iso8601)
        cal.timeZone = .current
        let now = Date()
        guard cal.component(.weekday, from: now) == 6, cal.component(.hour, from: now) >= 15,
              let monday = cal.dateInterval(of: .weekOfYear, for: now)?.start else { return }
        let day = DateFormatter()
        day.dateFormat = "yyyy-MM-dd"
        let start = day.string(from: monday), end = day.string(from: now)
        guard UserDefaults.standard.string(forKey: Defaults.weeklyDone) != start else { return }
        UserDefaults.standard.set(start, forKey: Defaults.weeklyDone)
        let id = "\(start)_\(end)_state-of-me"
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let ok = Pipeline.runAta(["week", "--from", start, "--to", end, "--format", "state-of-me"])
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard ok else { return }
                    self?.notify(id: "weekly-\(start)", category: Notif.weekly, title: L("This week's update is ready"),
                                 body: L("A “State of me” for this week, from the meetings and commitments. Click to review."),
                                 info: ["route": "#/atualizacao/" + id])
                }
            }
        }
    }

    // MARK: Calendar

    /// A meeting starts in a few minutes. For 1:1s, prepare the briefing first so it's
    /// ready when the notification is clicked.
    private func upcoming(_ meeting: CalendarMeeting) {
        guard meeting.isOneOnOne, let person = meeting.others.first else { return }
        let time = meeting.start.formatted(date: .omitted, time: .shortened)
        let queries = [person.email, person.name].compactMap { $0 }
        DispatchQueue.global(qos: .utility).async { [weak self] in
            let ready = queries.contains { Pipeline.runAta(["briefing", $0]) }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self?.notify(id: "briefing-\(meeting.id)", category: Notif.briefing,
                                 title: L("1:1 with {name} at {time}", ["name": person.name, "time": time]),
                                 body: ready ? L("The briefing is ready. Click to see it.")
                                             : L("Click to see what there is about {name}.", ["name": person.name]),
                                 info: ["route": Self.personRoute(queries)])
                }
            }
        }
    }

    private static func personRoute(_ queries: [String]) -> String {
        "#/quem?" + queries.map { "q=" + ($0.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "") }
            .joined(separator: "&")
    }

    private func pendingRecordings() -> [URL] {
        let items = (try? FileManager.default.contentsOfDirectory(
            at: Paths.recordings, includingPropertiesForKeys: [.isDirectoryKey])) ?? []
        return items.filter {
            (try? $0.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
                && !inFlight.contains($0.lastPathComponent)
                && $0.lastPathComponent != recorder?.folder.lastPathComponent
        }.sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    // MARK: Meeting detection

    private func micAppsChanged(_ apps: [String]) {
        let wasEmpty = micApps.isEmpty
        micApps = apps
        NSLog("ata: apps using microphone: %@", apps.joined(separator: ", "))
        if recorder == nil {
            if wasEmpty && !apps.isEmpty && suggestEnabled {
                notify(id: Notif.suggest, category: Notif.suggest,
                       title: L("{apps} is using the microphone", ["apps": apps.joined(separator: ", ")]),
                       body: L("Click to record this meeting."))
            }
            if apps.isEmpty {
                UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.suggest])
            }
        } else if !apps.isEmpty {
            callSeenWhileRecording = true
            endedNotified = false  // a call again: a later end warns again
        } else if callSeenWhileRecording && !endedNotified, let started = recorder?.startedAt {
            // The detector already debounces (~4 s); wait a bit more before warning.
            let endedAt = Date().timeIntervalSince(started) - 4
            DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
                MainActor.assumeIsolated {
                    guard let self, self.recorder != nil, self.micApps.isEmpty, !self.endedNotified else { return }
                    self.endedNotified = true
                    self.warnThenStop(title: L("The call ended"),
                                      reason: L("the call ended"),
                                      cutAt: endedAt + 30) { [weak self] in self?.micApps.isEmpty == true }
                }
            }
        }
        refreshStatus()
    }

    // MARK: Automatic stop

    /// Every second while recording: the other side silent for long, or a recording far
    /// longer than any meeting, means it was left running.
    private func checkAutoStop() {
        guard let rec = recorder, let started = rec.startedAt, !keepRecording, !autoStopPending else { return }
        if let silent = rec.secondsSinceOthersHeard, rec.secondsOthersHeard >= Self.othersHeardMinimum,
           silent >= Self.othersSilentLimit - Self.autoStopGrace {
            let cut = (rec.othersLastHeardAt ?? 0) + 60
            warnThenStop(title: L("No one has spoken in the call for {n} min", ["n": Int(silent / 60)]),
                         reason: L("no one had spoken in the call for {n} min", ["n": Int(Self.othersSilentLimit / 60)]),
                         cutAt: cut) { [weak rec] in (rec?.secondsSinceOthersHeard ?? 0) >= Self.othersSilentLimit }
        } else if Date().timeIntervalSince(started) >= Self.maxRecording - Self.autoStopGrace {
            warnThenStop(title: L("The recording is at {n} h", ["n": Int(Self.maxRecording / 3600)]),
                         reason: L("it reached {n} h", ["n": Int(Self.maxRecording / 3600)]), cutAt: nil) { true }
        }
    }

    /// Warns, and stops after `autoStopGrace` unless "Continuar a gravar" was chosen, the
    /// recording was stopped by hand, or `stillTrue` no longer holds (the call came back).
    /// `cutAt`: seconds into the recording where the meeting ended; processing drops the rest.
    private func warnThenStop(title: String, reason: String, cutAt: TimeInterval?, stillTrue: @escaping () -> Bool) {
        guard let rec = recorder, !keepRecording, !autoStopPending else { return }
        autoStopPending = true
        pendingCut = cutAt
        notify(id: Notif.ended, category: Notif.ended, title: title,
               body: L("I'll stop recording in {n} min. Still in the meeting? Keep recording.", ["n": Int(Self.autoStopGrace / 60)]))
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.autoStopGrace) { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.recorder === rec else { return }
                self.autoStopPending = false
                guard !self.keepRecording, stillTrue() else {
                    self.pendingCut = nil
                    UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.ended])
                    return
                }
                NSLog("ata: stopping by itself: %@", reason)
                if let cutAt { self.setEnd(cutAt, in: rec.folder) }
                self.stopRecording()
                self.notify(id: UUID().uuidString, category: Notif.done, title: L("I stopped the recording"),
                            body: L("Because {reason}. Processing the meeting.", ["reason": reason]))
            }
        }
    }

    /// Records where the meeting ended (meta.json "end_seconds"), for processing.
    private func setEnd(_ seconds: TimeInterval, in folder: URL) {
        let url = folder.appendingPathComponent("meta.json")
        var meta = (try? Data(contentsOf: url)).flatMap {
            try? JSONSerialization.jsonObject(with: $0) as? [String: Any]
        } ?? [:]
        meta["end_seconds"] = Int(max(seconds, 60))
        if let data = try? JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted]) {
            try? data.write(to: url)
        }
    }

    // MARK: Notifications

    private func notify(id: String, category: String, title: String, body: String, info: [String: String] = [:]) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.categoryIdentifier = category
        content.userInfo = info
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    private func notifyResult(_ result: PipelineResult) {
        NSLog("ata: pipeline ok=%d note=%@ log=%@", result.ok ? 1 : 0, result.notePath ?? "-", result.log.path)
        if result.discarded {
            notify(id: UUID().uuidString, category: Notif.done, title: L("Empty recording discarded"),
                   body: L("No speech was detected, so no note was made."), info: [:])
        } else if result.ok, let path = result.notePath, result.review > 0 {
            let saved = result.title ?? L("Meeting saved")
            notify(id: UUID().uuidString, category: Notif.doneReview, title: "✓ \(saved)",
                   body: result.review == 1
                       ? L("Note saved. There's 1 thing to review (voices, people, commitments).")
                       : L("Note saved. There are {n} things to review (voices, people, commitments).", ["n": result.review]),
                   info: ["path": path, "route": "#/rever"])
        } else if result.ok, let path = result.notePath {
            notify(id: UUID().uuidString, category: Notif.done, title: "✓ \(result.title ?? L("Meeting saved"))",
                   body: L("Note saved in the second brain. Click to open."), info: ["path": path])
        } else {
            notify(id: UUID().uuidString, category: Notif.failed, title: L("Processing the meeting failed"),
                   body: L("The audio was kept. Click to see the log."), info: ["path": result.log.path])
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            willPresent notification: UNNotification) async
        -> UNNotificationPresentationOptions {
        [.banner, .sound]
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter,
                                            didReceive response: UNNotificationResponse) async {
        let category = response.notification.request.content.categoryIdentifier
        let action = response.actionIdentifier
        let path = response.notification.request.content.userInfo["path"] as? String
        let route = response.notification.request.content.userInfo["route"] as? String
        await MainActor.run {
            switch category {
            case Notif.briefing where action == Notif.recordAction:
                startRecording()
            case Notif.briefing:
                brainWindow.show(route: route)
            case Notif.suggest where action == Notif.recordAction || action == UNNotificationDefaultActionIdentifier:
                startRecording()
            case Notif.ended where action == Notif.keepAction:
                keepRecording = true
                autoStopPending = false
                pendingCut = nil
            case Notif.ended where action == Notif.stopAction || action == UNNotificationDefaultActionIdentifier:
                if let rec = recorder, let cut = pendingCut { setEnd(cut, in: rec.folder) }
                stopRecording()
            case Notif.doneReview where action == Notif.reviewAction:
                brainWindow.show(route: route)
            case Notif.done, Notif.doneReview:
                if let path { openNote(URL(fileURLWithPath: path)) }
            case Notif.weekly:
                brainWindow.show(route: route)
            case Notif.failed:
                if let path { NSWorkspace.shared.open(URL(fileURLWithPath: path)) }
            default:
                break
            }
        }
    }

    // MARK: Status item

    private func refreshStatus() {
        guard let button = statusItem?.button else { return }
        let symbol: String
        var color: NSColor?  // tints only the symbol; the title keeps the menu bar's own text color
        var title = ""
        if let started = recorder?.startedAt {
            symbol = "record.circle.fill"
            color = .systemRed
            let secs = Int(Date().timeIntervalSince(started))
            title = secs >= 3600
                ? String(format: " %d:%02d:%02d", secs / 3600, secs % 3600 / 60, secs % 60)
                : String(format: " %02d:%02d", secs / 60, secs % 60)
        } else if !inFlight.isEmpty {
            symbol = "hourglass"
        } else if !micApps.isEmpty {
            symbol = "waveform.badge.mic"
            color = .systemOrange
        } else {
            symbol = "waveform"
        }
        var image = NSImage(systemSymbolName: symbol, accessibilityDescription: "Ata")
            ?? NSImage(systemSymbolName: "waveform", accessibilityDescription: "Ata")
        if let color {
            image = image?.withSymbolConfiguration(NSImage.SymbolConfiguration(paletteColors: [color]))
            image?.isTemplate = false
        } else {
            image?.isTemplate = true  // adapts to light/dark menu bar
        }
        button.contentTintColor = nil
        button.image = image
        button.imagePosition = .imageLeading
        button.font = .monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        button.title = title
    }

    // MARK: Menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        handlers.removeAll(keepingCapacity: true)

        if !Pipeline.missingDependencies().isEmpty {
            menu.addItem(item(L("Finish setup…")) { [weak self] in self?.runSetup() })
            menu.addItem(.separator())
        }
        if recorder != nil {
            menu.addItem(disabled(L("● Recording: {time}", ["time": statusItem.button?.title.trimmingCharacters(in: .whitespaces) ?? ""])))
            menu.addItem(item(L("Stop and process"), key: "s") { [weak self] in self?.stopRecording() })
        } else {
            if !micApps.isEmpty {
                menu.addItem(disabled(L("Microphone in use: {apps}", ["apps": micApps.joined(separator: ", ")])))
            }
            menu.addItem(item(L("Record meeting"), key: "r") { [weak self] in self?.startRecording() })
        }

        if !inFlight.isEmpty {
            let n = inFlight.count
            menu.addItem(disabled(n == 1 ? L("Processing 1 recording…")
                                         : L("Processing {n} recordings…", ["n": n])))
        }
        let pending = pendingRecordings()
        if !pending.isEmpty {
            menu.addItem(item(L("Process pending recordings ({n})", ["n": pending.count])) { [weak self] in
                pending.forEach { self?.process(folder: $0) }
            })
        }

        menu.addItem(.separator())
        menu.addItem(item(L("Open Ata"), key: "o") { [weak self] in self?.brainWindow.show() })
        if calendarEnabled, let next = calendar.next() {
            let time = next.start.formatted(date: .omitted, time: .shortened)
            let label = L("Next: {time} · {title}", ["time": time, "title": next.title])
            if next.isOneOnOne, let person = next.others.first {
                let route = Self.personRoute([person.email, person.name].compactMap { $0 })
                menu.addItem(item(label + " " + L("(see person)")) { [weak self] in self?.brainWindow.show(route: route) })
            } else {
                menu.addItem(disabled(label))
            }
        }
        let recent = NSMenuItem(title: L("Recent meetings"), action: nil, keyEquivalent: "")
        recent.submenu = recentMeetingsMenu()
        menu.addItem(recent)
        menu.addItem(item(L("Open the second brain folder")) {
            try? FileManager.default.createDirectory(at: Paths.meetings, withIntermediateDirectories: true)
            NSWorkspace.shared.open(Paths.brain)
        })
        menu.addItem(item(L("Ask…")) { [weak self] in self?.brainWindow.show(route: "#/perguntar") })
        if ["", "claude-code"].contains(Config.value("ATA_LLM_PROVIDER") ?? "") {  // the agent that reads the folder
            menu.addItem(item(L("Open in Claude Code…")) { [weak self] in self?.openClaude() })
        }
        menu.addItem(item(L("Export the second brain…")) { [weak self] in self?.exportBrain() })

        menu.addItem(.separator())
        menu.addItem(toggle(L("Summarize meetings"), on: summaryEnabled) { [weak self] in
            self?.summaryEnabled.toggle()
        })
        menu.addItem(toggle(L("Suggest recording when an app uses the microphone"), on: suggestEnabled) { [weak self] in
            self?.suggestEnabled.toggle()
        })
        menu.addItem(toggle(L("Use the calendar (briefing before 1:1s)"), on: calendarEnabled) { [weak self] in
            guard let self else { return }
            self.calendarEnabled.toggle()
            self.calendarEnabled ? self.calendar.start() : self.calendar.stop()
        })
        menu.addItem(toggle(L("Prepare the week's update on Fridays"), on: weeklyEnabled) { [weak self] in
            self?.weeklyEnabled.toggle()
        })
        menu.addItem(toggle(L("Open at login"), on: SMAppService.mainApp.status == .enabled) { [weak self] in
            self?.toggleLoginItem()
        })

        menu.addItem(.separator())
        menu.addItem(item(L("Quit"), key: "q") {
            // applicationWillTerminate stops an active recording; its audio is kept as "pending".
            NSApp.terminate(nil)
        })
    }

    private func recentMeetingsMenu() -> NSMenu {
        let submenu = NSMenu()
        let notes = ((try? FileManager.default.contentsOfDirectory(
            at: Paths.meetings, includingPropertiesForKeys: nil)) ?? [])
            .filter { $0.pathExtension == "md" }
            .sorted { $0.lastPathComponent > $1.lastPathComponent }
            .prefix(12)
        if notes.isEmpty { submenu.addItem(disabled(L("No meetings yet"))) }
        for note in notes {
            submenu.addItem(item(Self.menuLabel(for: note)) { [weak self] in self?.openNote(note) })
        }
        return submenu
    }

    /// "30/11 14:00 · Planeamento do lançamento" from the note's name and frontmatter.
    private static func menuLabel(for note: URL) -> String {
        let name = note.deletingPathExtension().lastPathComponent  // 2026-11-30-1400-slug
        let parts = name.split(separator: "-", maxSplits: 4).map(String.init)
        var label = name
        if parts.count >= 4, parts[3].count == 4 {
            label = "\(parts[2])/\(parts[1]) \(parts[3].prefix(2)):\(parts[3].suffix(2))"
        }
        if let handle = try? FileHandle(forReadingFrom: note),
           let head = String(data: handle.readData(ofLength: 2048), encoding: .utf8),
           let line = head.split(separator: "\n").first(where: { $0.hasPrefix("title:") }) {
            let title = line.dropFirst("title:".count).trimmingCharacters(in: CharacterSet(charactersIn: " \""))
            label += " · " + title
        }
        return label
    }

    /// A meeting note opens in the window (summary, transcript, audio); anything else in Finder's default app.
    private func openNote(_ note: URL) {
        if note.pathExtension == "md", note.deletingLastPathComponent().standardizedFileURL == Paths.meetings.standardizedFileURL {
            let stem = note.deletingPathExtension().lastPathComponent
            brainWindow.show(route: "#/reuniao/" + (stem.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? stem))
        } else {
            NSWorkspace.shared.open(note)
        }
    }

    /// A second brain from an older version (Portuguese folder names) is converted once,
    /// after a full export; `ata migrate` does nothing when it's already current.
    private func migrateBrainIfNeeded() {
        let fm = FileManager.default
        let info = Paths.brain.appendingPathComponent(".ata/brain.json")
        guard !fm.fileExists(atPath: info.path),
              ["reunioes", "pessoas", "compromissos.md"].contains(where: {
                  fm.fileExists(atPath: Paths.brain.appendingPathComponent($0).path) }) else { return }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let (ok, output) = Pipeline.runAtaOutput(["migrate"])
            DispatchQueue.main.async {
                if ok {
                    self?.notify(id: "migrate", category: Notif.done, title: L("Second brain converted"),
                                 body: L("Folders and fields now have English names; the content didn't change. There's a full copy from before in ~/.local/share/ata/backups."))
                } else {
                    self?.showAlert(L("Couldn't convert the second brain"),
                                    String(output.suffix(400)) + "\n\n" + L("Run in Terminal:") + " ata migrate")
                }
            }
        }
    }

    /// Everything in the second brain as one .zip in Downloads, shown in Finder.
    private func exportBrain() {
        notify(id: "export", category: Notif.done, title: L("Exporting the second brain…"),
               body: L("Notes, people, commitments, audio and voices in a .zip in Downloads."))
        let downloads = Paths.home.appendingPathComponent("Downloads").path
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let (ok, output) = Pipeline.runAtaOutput(["export", "--out", downloads])
            let path = output.split(separator: "\n").last(where: { $0.hasPrefix("✓ ") }).map { String($0.dropFirst(2)) }
            DispatchQueue.main.async {
                if ok, let path {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
                } else {
                    self?.showAlert(L("The export failed"), String(output.suffix(400)))
                }
            }
        }
    }

    private func openClaude() {
        // Same Claude profile as the pipeline (ATA_CLAUDE_CONFIG_DIR), e.g. the company account.
        var command = "cd '\(Paths.brain.path)' && claude"
        if let profile = Config.value("ATA_CLAUDE_CONFIG_DIR"), !profile.isEmpty {
            command = "cd '\(Paths.brain.path)' && CLAUDE_CONFIG_DIR=\(profile) claude"
        }
        let script = "tell application \"Terminal\"\nactivate\ndo script \"\(command)\"\nend tell"
        var error: NSDictionary?
        NSAppleScript(source: script)?.executeAndReturnError(&error)
        if error != nil { NSWorkspace.shared.open(Paths.brain) }
    }

    private func toggleLoginItem() {
        do {
            if SMAppService.mainApp.status == .enabled {
                try SMAppService.mainApp.unregister()
            } else {
                try SMAppService.mainApp.register()
            }
        } catch {
            showAlert(L("Couldn't change opening at login"), error.localizedDescription)
        }
    }

    private func showAlert(_ title: String, _ text: String) {
        NSApp.activate(ignoringOtherApps: true)
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = text
        alert.runModal()
    }

    // MARK: Menu item helpers

    private var handlers: [ClosureTarget] = []

    private func item(_ title: String, key: String = "", _ handler: @escaping () -> Void) -> NSMenuItem {
        let target = ClosureTarget(handler)
        handlers.append(target)
        let item = NSMenuItem(title: title, action: #selector(ClosureTarget.fire), keyEquivalent: key)
        item.target = target
        return item
    }

    private func toggle(_ title: String, on: Bool, _ handler: @escaping () -> Void) -> NSMenuItem {
        let item = self.item(title, handler)
        item.state = on ? .on : .off
        return item
    }

    private func disabled(_ title: String) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.isEnabled = false
        return item
    }

}

final class ClosureTarget: NSObject {
    private let handler: () -> Void
    init(_ handler: @escaping () -> Void) { self.handler = handler }
    @objc func fire() { handler() }
}
