import AppKit
import AtaCore
import ServiceManagement
import UserNotifications

private enum Notif {
    static let suggest = "SUGGEST"
    static let ended = "ENDED"
    static let done = "DONE"
    static let failed = "FAILED"
    static let recordAction = "RECORD"
    static let stopAction = "STOP"
}

private enum Defaults {
    static let summary = "summary"
    static let suggest = "suggest"
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, UNUserNotificationCenterDelegate {
    private var statusItem: NSStatusItem!
    private let menu = NSMenu()
    private let detector = MeetingDetector()
    private let processingQueue = DispatchQueue(label: "ata.pipeline")

    private var recorder: MeetingRecorder?
    private var tick: Timer?
    private var inFlight = Set<String>()  // recording folders being processed
    private var micApps: [String] = []
    private var callSeenWhileRecording = false
    private var endedNotified = false

    private var summaryEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Defaults.summary) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: Defaults.summary) }
    }
    private var suggestEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Defaults.suggest) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: Defaults.suggest) }
    }

    // MARK: Lifecycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.autosaveName = "AtaStatusItem"  // remembers the position after ⌘-dragging it
        statusItem.menu = menu
        menu.delegate = self
        menu.autoenablesItems = false
        refreshStatus()

        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.setNotificationCategories([
            UNNotificationCategory(identifier: Notif.suggest,
                                   actions: [UNNotificationAction(identifier: Notif.recordAction, title: "Gravar")],
                                   intentIdentifiers: []),
            UNNotificationCategory(identifier: Notif.ended,
                                   actions: [UNNotificationAction(identifier: Notif.stopAction, title: "Parar e processar")],
                                   intentIdentifiers: []),
        ])
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in }

        detector.onChange = { [weak self] apps in
            MainActor.assumeIsolated { self?.micAppsChanged(apps) }
        }
        detector.start()
    }

    /// ata://record, ata://stop, ata://toggle, ata://process-pending (for Raycast, Shortcuts, scripts).
    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls where url.scheme == "ata" {
            switch url.host {
            case "record": startRecording()
            case "stop": stopRecording()
            case "toggle": recorder == nil ? startRecording() : stopRecording()
            case "process-pending": pendingRecordings().forEach { process(folder: $0) }
            default: NSLog("ata: unknown URL %@", url.absoluteString)
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        // Keep the audio; it shows up under "pending recordings" on next launch.
        recorder?.stop()
    }

    // MARK: Recording

    private func startRecording() {
        guard recorder == nil else { return }
        Task { @MainActor in
            guard await MeetingRecorder.requestMicrophoneAccess() else {
                showAlert("Sem acesso ao microfone",
                          "Ative o Ata em Definições do Sistema → Privacidade e Segurança → Microfone.")
                return
            }
            let folder = Paths.recordings.appendingPathComponent(MeetingRecorder.folderName())
            let rec = MeetingRecorder(folder: folder)
            do {
                try rec.start()
            } catch {
                try? FileManager.default.removeItem(at: folder)
                showAlert("Não foi possível gravar",
                          error.localizedDescription
                            + "\n\nConfirme em Definições do Sistema → Privacidade e Segurança que o Ata tem acesso a "
                            + "Microfone e a Gravação de áudio do sistema.")
                return
            }
            recorder = rec
            NSLog("ata: recording to %@", folder.path)
            callSeenWhileRecording = !micApps.isEmpty
            endedNotified = false
            UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.suggest])
            let timer = Timer(timeInterval: 1, repeats: true) { [weak self] _ in
                MainActor.assumeIsolated { self?.refreshStatus() }
            }
            RunLoop.main.add(timer, forMode: .common)
            tick = timer
            refreshStatus()
        }
    }

    private func stopRecording() {
        guard let rec = recorder else { return }
        rec.stop()
        NSLog("ata: stopped recording %@", rec.folder.path)
        recorder = nil
        tick?.invalidate()
        tick = nil
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.ended])
        process(folder: rec.folder)
    }

    private func process(folder: URL) {
        guard !inFlight.contains(folder.lastPathComponent) else { return }
        inFlight.insert(folder.lastPathComponent)
        refreshStatus()
        let summary = summaryEnabled
        processingQueue.async {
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
                       title: "\(apps.joined(separator: ", ")) está a usar o microfone",
                       body: "Clique para gravar esta reunião.")
            }
            if apps.isEmpty {
                UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [Notif.suggest])
            }
        } else if !apps.isEmpty {
            callSeenWhileRecording = true
        } else if callSeenWhileRecording && !endedNotified {
            // The detector already debounces; wait a bit more before nagging.
            DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
                MainActor.assumeIsolated {
                    guard let self, self.recorder != nil, self.micApps.isEmpty, !self.endedNotified else { return }
                    self.endedNotified = true
                    self.notify(id: Notif.ended, category: Notif.ended,
                                title: "A chamada parece ter terminado",
                                body: "Clique para parar a gravação e processar.")
                }
            }
        }
        refreshStatus()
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
            notify(id: UUID().uuidString, category: Notif.done, title: "Gravação vazia descartada",
                   body: "Não foi detetada fala, por isso não foi criada nenhuma nota.", info: [:])
        } else if result.ok, let path = result.notePath {
            notify(id: UUID().uuidString, category: Notif.done, title: "✓ \(result.title ?? "Reunião guardada")",
                   body: "Nota guardada no second brain. Clique para abrir.", info: ["path": path])
        } else {
            notify(id: UUID().uuidString, category: Notif.failed, title: "Falhou o processamento da reunião",
                   body: "O áudio foi mantido. Clique para ver o log.", info: ["path": result.log.path])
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
        await MainActor.run {
            switch category {
            case Notif.suggest where action == Notif.recordAction || action == UNNotificationDefaultActionIdentifier:
                startRecording()
            case Notif.ended where action == Notif.stopAction || action == UNNotificationDefaultActionIdentifier:
                stopRecording()
            case Notif.done, Notif.failed:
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

        if recorder != nil {
            menu.addItem(disabled("● A gravar: \(statusItem.button?.title.trimmingCharacters(in: .whitespaces) ?? "")"))
            menu.addItem(item("Parar e processar", key: "s") { [weak self] in self?.stopRecording() })
        } else {
            if !micApps.isEmpty {
                menu.addItem(disabled("Microfone em uso: \(micApps.joined(separator: ", "))"))
            }
            menu.addItem(item("Gravar reunião", key: "r") { [weak self] in self?.startRecording() })
        }

        if !inFlight.isEmpty {
            let n = inFlight.count
            menu.addItem(disabled(n == 1 ? "A processar 1 gravação…" : "A processar \(n) gravações…"))
        }
        let pending = pendingRecordings()
        if !pending.isEmpty {
            menu.addItem(item("Processar gravações pendentes (\(pending.count))") { [weak self] in
                pending.forEach { self?.process(folder: $0) }
            })
        }

        menu.addItem(.separator())
        let recent = NSMenuItem(title: "Reuniões recentes", action: nil, keyEquivalent: "")
        recent.submenu = recentMeetingsMenu()
        menu.addItem(recent)
        menu.addItem(item("Abrir second brain") {
            try? FileManager.default.createDirectory(at: Paths.meetings, withIntermediateDirectories: true)
            NSWorkspace.shared.open(Paths.brain)
        })
        menu.addItem(item("Perguntar ao Claude…") { [weak self] in self?.openClaude() })

        menu.addItem(.separator())
        menu.addItem(toggle("Resumir com o Claude", on: summaryEnabled) { [weak self] in
            self?.summaryEnabled.toggle()
        })
        menu.addItem(toggle("Sugerir gravação quando uma app usa o microfone", on: suggestEnabled) { [weak self] in
            self?.suggestEnabled.toggle()
        })
        menu.addItem(toggle("Abrir ao iniciar sessão", on: SMAppService.mainApp.status == .enabled) { [weak self] in
            self?.toggleLoginItem()
        })

        menu.addItem(.separator())
        menu.addItem(item("Sair", key: "q") {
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
        if notes.isEmpty { submenu.addItem(disabled("Ainda não há reuniões")) }
        for note in notes {
            submenu.addItem(item(Self.menuLabel(for: note)) { NSWorkspace.shared.open(note) })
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
           let line = head.split(separator: "\n").first(where: { $0.hasPrefix("titulo:") }) {
            let title = line.dropFirst("titulo:".count).trimmingCharacters(in: CharacterSet(charactersIn: " \""))
            label += " · " + title
        }
        return label
    }

    private func openClaude() {
        let script = "tell application \"Terminal\"\nactivate\ndo script \"cd \(Paths.brain.path) && claude\"\nend tell"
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
            showAlert("Não foi possível alterar o arranque automático", error.localizedDescription)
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
