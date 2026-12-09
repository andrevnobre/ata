// The app's window: the second brain UI (web/ served by `ata serve`) in a WKWebView.
//
// The server runs as a child process bound to 127.0.0.1 on a random port; it's
// started the first time the window opens and stopped when the app quits.

import AppKit
import WebKit

@MainActor
final class BrainWindow: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandlerWithReply {
    /// For the page's "add to calendar" (window.webkit.messageHandlers.ata).
    var calendar: CalendarWatcher?
    private var window: NSWindow?
    private var webView: WKWebView?
    private var server: Process?
    private var baseURL: URL?
    private var waiting: [(URL?) -> Void] = []

    /// Show the window, optionally at a route of the page ("#/pessoa/marta").
    func show(route: String? = nil) {
        startServer { [weak self] base in
            guard let self else { return }
            guard let base else {
                let alert = NSAlert()
                alert.messageText = L("Couldn't open Ata")
                alert.informativeText = L("The local server didn't start. See {log}.", ["log": Paths.logs.appendingPathComponent("ui.log").path])
                alert.runModal()
                return
            }
            let target = route.map { URL(string: base.absoluteString + $0) ?? base } ?? base
            let window = self.window ?? self.makeWindow()
            if route != nil || self.webView?.url == nil {
                self.webView?.load(URLRequest(url: target))
            }
            NSApp.setActivationPolicy(.regular)  // Dock icon and ⌘-Tab while the window is open
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    func stopServer() {
        server?.terminate()
        server = nil
    }

    // MARK: Server

    private func startServer(_ done: @escaping (URL?) -> Void) {
        if let baseURL, server?.isRunning == true { return done(baseURL) }
        waiting.append(done)
        guard waiting.count == 1 else { return }  // already starting

        let process = Process()
        process.executableURL = URL(fileURLWithPath: Paths.script)
        process.arguments = ["serve", "--no-browser"]
        process.environment = Pipeline.environment()
        let out = Pipe()
        process.standardOutput = out
        try? FileManager.default.createDirectory(at: Paths.logs, withIntermediateDirectories: true)
        let log = Paths.logs.appendingPathComponent("ui.log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        process.standardError = try? FileHandle(forWritingTo: log)

        let buffer = OutputBuffer()
        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = String(decoding: handle.availableData, as: UTF8.self)
            if chunk.isEmpty { handle.readabilityHandler = nil; return }
            // "ATA_UI http://127.0.0.1:PORT/"
            guard let line = buffer.append(chunk).split(separator: "\n").first(where: { $0.hasPrefix("ATA_UI ") }),
                  let url = URL(string: String(line.dropFirst(7))) else { return }
            handle.readabilityHandler = nil
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.serverReady(url) } }
        }
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.serverReady(nil) } }
        }
        do {
            try process.run()
            server = process
        } catch {
            NSLog("ata: could not start ui server: %@", error.localizedDescription)
            serverReady(nil)
        }
    }

    private func serverReady(_ url: URL?) {
        baseURL = url
        if url == nil { server = nil }
        let callbacks = waiting
        waiting.removeAll()
        callbacks.forEach { $0(url) }
    }

    // MARK: Window

    private func makeWindow() -> NSWindow {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "ata")
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true

        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1200, height: 820),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.title = "Ata"
        window.contentView = web
        window.minSize = NSSize(width: 560, height: 420)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.center()
        window.setFrameAutosaveName("AtaMainWindow")
        self.window = window
        self.webView = web
        return window
    }

    func windowWillClose(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)  // back to a menu bar–only app
    }

    // MARK: Web view

    /// Links outside the local server open in the default browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        if let url = action.request.url, url.host != baseURL?.host || url.port != baseURL?.port,
           url.scheme == "http" || url.scheme == "https" {
            NSWorkspace.shared.open(url)
            return decisionHandler(.cancel)
        }
        decisionHandler(.allow)
    }

    /// target="_blank" links.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    /// window.prompt() (used by "+ Pessoa").
    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: L("Cancel"))
        alert.window.initialFirstResponder = field
        completionHandler(alert.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        completionHandler()
    }

    /// window.confirm() (removing a document).
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: L("Cancel"))
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    // MARK: Bridge for the page

    /// {action: "calendars"} → [{id, title, account, default}]
    /// {action: "addEvent", title, notes, start: "2026-12-03" | "2026-12-03T10:00", minutes, calendar}
    ///   → name of the calendar it went into
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        let origin = message.frameInfo.securityOrigin
        guard origin.host == baseURL?.host, origin.port == baseURL?.port ?? 0,
              let body = message.body as? [String: Any], let calendar else {
            return replyHandler(nil, L("request refused"))
        }
        calendar.ensureAccess { granted in
            guard granted else {
                return replyHandler(nil, L("No access to the calendar: System Settings → Privacy & Security → Calendars → Ata"))
            }
            switch body["action"] as? String {
            case "calendars":
                replyHandler(calendar.writableCalendars(), nil)
            case "addEvent":
                let start = body["start"] as? String ?? ""
                let allDay = !start.contains("T")
                let parser = DateFormatter()
                parser.locale = Locale(identifier: "en_US_POSIX")
                parser.timeZone = .current
                parser.dateFormat = allDay ? "yyyy-MM-dd" : "yyyy-MM-dd'T'HH:mm"
                guard let date = parser.date(from: start) else { return replyHandler(nil, L("invalid date")) }
                do {
                    let name = try calendar.addEvent(title: body["title"] as? String ?? L("Commitment"),
                                                     notes: body["notes"] as? String ?? "", start: date,
                                                     allDay: allDay, minutes: body["minutes"] as? Int ?? 30,
                                                     calendarID: body["calendar"] as? String)
                    replyHandler(name, nil)
                } catch {
                    replyHandler(nil, error.localizedDescription)
                }
            default:
                replyHandler(nil, L("unknown action"))
            }
        }
    }

    /// The server died (e.g. the Mac slept for long): restart it and reload.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { retry() }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        retry()
    }

    private func retry() {
        guard server?.isRunning != true else { return }
        let route = webView?.url?.fragment.map { "#" + $0 }
        baseURL = nil
        show(route: route ?? "#/")
    }
}

/// Accumulates the server's stdout; the pipe's handler runs on one background queue at a time.
private final class OutputBuffer: @unchecked Sendable {
    private var text = ""
    private let lock = NSLock()
    func append(_ chunk: String) -> String {
        lock.lock(); defer { lock.unlock() }
        text += chunk
        return text
    }
}

/// A main menu so the usual shortcuts (copy, paste, undo, close…) work in the window.
@MainActor
func installMainMenu() {
    let main = NSMenu()

    let appItem = NSMenuItem()
    let appMenu = NSMenu()
    appMenu.addItem(withTitle: "Esconder o Ata", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
    appMenu.addItem(.separator())
    appMenu.addItem(withTitle: "Sair do Ata", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    appItem.submenu = appMenu
    main.addItem(appItem)

    let editItem = NSMenuItem()
    let edit = NSMenu(title: "Editar")
    edit.addItem(withTitle: "Desfazer", action: Selector(("undo:")), keyEquivalent: "z")
    let redo = edit.addItem(withTitle: "Refazer", action: Selector(("redo:")), keyEquivalent: "z")
    redo.keyEquivalentModifierMask = [.command, .shift]
    edit.addItem(.separator())
    edit.addItem(withTitle: "Cortar", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
    edit.addItem(withTitle: "Copiar", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
    edit.addItem(withTitle: "Colar", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
    edit.addItem(withTitle: "Selecionar tudo", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
    editItem.submenu = edit
    main.addItem(editItem)

    let windowItem = NSMenuItem()
    let windowMenu = NSMenu(title: "Janela")
    windowMenu.addItem(withTitle: "Fechar", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    windowMenu.addItem(withTitle: "Minimizar", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
    windowItem.submenu = windowMenu
    main.addItem(windowItem)

    NSApp.mainMenu = main
}
