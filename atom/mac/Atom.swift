// Atom's Mac app: one window, one icon and a small one in the menu bar. It starts Atom, shows its private page and stops it on quit.
import AppKit
import Carbon.HIToolbox
import UserNotifications
import WebKit

final class App: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler,
                 UNUserNotificationCenterDelegate {
    private var window: NSWindow!
    private var web: WKWebView!
    private var server: Process?
    private var keepAlive: Pipe?  // Atom quits when this closes, so it never outlives the app
    private var starting = false
    private var tries = 0
    private var bar: NSStatusItem!

    func applicationDidFinishLaunching(_ note: Notification) {
        let options = WKWebViewConfiguration()
        options.mediaTypesRequiringUserActionForPlayback = []
        options.userContentController.add(self, name: "atom")
        web = WKWebView(frame: .zero, configuration: options)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.underPageBackgroundColor = .windowBackgroundColor

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1080, height: 760),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Atom"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.backgroundColor = NSColor(name: nil) { look in
            look.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua
                ? NSColor(srgbRed: 0.051, green: 0.055, blue: 0.063, alpha: 1) : NSColor(srgbRed: 0.98, green: 0.98, blue: 0.98, alpha: 1)
        }
        window.minSize = NSSize(width: 420, height: 520)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("Atom")
        buildMenu()
        buildMenuBarIcon()
        listenForShortcut()
        setUpNotifications()
        show()
        start()
    }

    // Starting Atom. It prints its private address, whether it is new or already running.
    private func start() {
        guard !starting, let command = Bundle.main.object(forInfoDictionaryKey: "AtomCommand") as? [String],
              let program = command.first else { return }
        starting = true
        let process = Process(), words = Pipe(), alive = Pipe()
        process.executableURL = URL(fileURLWithPath: program)
        process.arguments = Array(command.dropFirst())
        process.standardOutput = words
        process.standardInput = alive
        process.standardError = FileHandle.nullDevice
        do { try process.run() } catch { starting = false; return explain("Atom's files have moved. Install Atom again.") }
        server = process
        keepAlive = alive
        DispatchQueue.global().async {
            // The first line is the address. Every later one is something to tell the owner.
            var heard = Data(), first = true
            func open(_ line: String) {
                first = false
                DispatchQueue.main.async {
                    self.starting = false
                    if let address = URL(string: line), address.host == "127.0.0.1" { self.web.load(URLRequest(url: address)) }
                    else { self.explain("Atom couldn't start. Quit it and open it again.") }
                }
            }
            while true {
                let piece = words.fileHandleForReading.availableData
                if piece.isEmpty { break }
                heard.append(piece)
                while let end = heard.firstIndex(of: 10) {
                    let line = Data(heard[heard.startIndex..<end])
                    heard = Data(heard[heard.index(after: end)...])
                    if first { open(String(decoding: line, as: UTF8.self)); continue }
                    guard let told = try? JSONSerialization.jsonObject(with: line) as? [String: Any], let text = told["notify"] as? String else { continue }
                    DispatchQueue.main.async { self.notify(text, item: told["item"] as? Int) }
                }
            }
            if first { open("") }
        }
    }

    // Notifications: the Mac's own, with Atom's name and icon. A reminder can be ticked off or put back right there.
    private func setUpNotifications() {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.setNotificationCategories([UNNotificationCategory(identifier: "reminder", actions: [
            UNNotificationAction(identifier: "finish", title: "Done"), UNNotificationAction(identifier: "later", title: "In 10 minutes"),
        ], intentIdentifiers: [])])
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in self.checkNotifications() }
    }
    private func checkNotifications() {
        UNUserNotificationCenter.current().getNotificationSettings { now in
            let allowed = now.authorizationStatus == .authorized && now.alertSetting == .enabled
            DispatchQueue.main.async { self.web.evaluateJavaScript("notifications(\(allowed)); 1", completionHandler: nil) }
        }
    }
    private func notify(_ text: String, item: Int?) {
        let note = UNMutableNotificationContent(), reminder = "Reminder: "
        note.title = text.hasPrefix(reminder) ? "Reminder" : "Atom"
        note.body = text.hasPrefix(reminder) ? String(text.dropFirst(reminder.count)) : text
        note.sound = .default
        if let item { note.categoryIdentifier = "reminder"; note.userInfo = ["item": item] }
        let center = UNUserNotificationCenter.current()
        center.getNotificationSettings { now in
            guard now.authorizationStatus == .authorized else { return self.notifyAnotherWay(text) }
            center.add(UNNotificationRequest(identifier: UUID().uuidString, content: note, trigger: nil)) { error in
                if error != nil { self.notifyAnotherWay(text) }
            }
        }
    }
    // Without permission, the Mac can still show one under another name. The words are passed as data, never as script.
    private func notifyAnotherWay(_ text: String) {
        let script = Process()
        script.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        script.arguments = ["-e", "on run argv", "-e", "display notification (item 1 of argv) with title \"Atom\" sound name \"default\"", "-e", "end run", text]
        try? script.run()
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent note: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list, .sound])  // also while Atom is in front
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive answer: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        let item = answer.notification.request.content.userInfo["item"] as? Int, what = answer.actionIdentifier
        DispatchQueue.main.async {
            if let item, what == "finish" || what == "later" {
                self.web.evaluateJavaScript("post('/api/memory', { what: '\(what)', id: \(item) }).then(() => { refresh(); lookAtDay(); }).catch(() => {}); 1",
                                            completionHandler: nil)
            } else if what == UNNotificationDefaultActionIdentifier { self.show() }
            done()
        }
    }
    // The page's own button, when notifications are off: ask, and if that was answered before, open the right settings.
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.body as? String == "notifications" else { return }
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { allowed, _ in
            self.checkNotifications()
            guard !allowed, let url = URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension") else { return }
            DispatchQueue.main.async { NSWorkspace.shared.open(url) }
        }
    }

    private func explain(_ text: String) {
        let alert = NSAlert()
        alert.messageText = text
        alert.runModal()
    }

    private func again() {
        guard tries < 5 else { return explain("Atom stopped and won't start again. Quit it and open it again.") }
        tries += 1
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.start() }
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) { tries = 0; checkNotifications() }
    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { again() }
    }
    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { view.reload() }

    // Only Atom's own page opens here. Everything else goes to the owner's browser.
    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if url.host == "127.0.0.1" && url.port == 8765 { return decisionHandler(.allow) }
        if url.scheme == "https" { NSWorkspace.shared.open(url) }
        decisionHandler(.cancel)
    }
    // Choosing a file, such as the Google sign-in file.
    func webView(_ view: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.begin { completionHandler($0 == .OK ? panel.urls : nil) }
    }
    func webView(_ view: WKWebView, createWebViewWith options: WKWebViewConfiguration, for action: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url, url.scheme == "https" { NSWorkspace.shared.open(url) }
        return nil
    }
    func webView(_ view: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo,
                 type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(origin.host == "127.0.0.1" && type == .microphone ? .grant : .deny)  // macOS still asks the owner
    }

    // Closing the window keeps Atom ready. Quitting stops it.
    @objc private func show() {
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        web.evaluateJavaScript("document.getElementById('text')?.focus()", completionHandler: nil)
    }
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool { show(); return true }
    func applicationDidBecomeActive(_ note: Notification) {
        checkNotifications()
        // If Atom was first opened another way and that has ended, start it here.
        guard !starting, server?.isRunning != true, web.url != nil else { return }
        web.evaluateJavaScript("fetch('/api/state').then(() => 1)") { _, error in if error != nil { self.start() } }
    }
    func applicationWillTerminate(_ note: Notification) {
        try? keepAlive?.fileHandleForWriting.close()
        server?.interrupt()
    }

    // Control-Option-Space brings Atom up from anywhere. This needs no special permission.
    private func listenForShortcut() {
        var kind = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, me in
            let app = Unmanaged<App>.fromOpaque(me!).takeUnretainedValue()
            DispatchQueue.main.async { app.toggle() }
            return noErr
        }, 1, &kind, Unmanaged.passUnretained(self).toOpaque(), nil)
        var key: EventHotKeyRef?
        RegisterEventHotKey(UInt32(kVK_Space), UInt32(controlKey | optionKey), EventHotKeyID(signature: 0x41544F4D, id: 1),
                            GetApplicationEventTarget(), 0, &key)
    }
    private func toggle() { NSApp.isActive && window.isVisible ? NSApp.hide(nil) : show() }

    // The menu bar icon: Atom is one click away while other apps are in front.
    private func buildMenuBarIcon() {
        // Near the clock at first, where no app's own menus can cover it. The owner can still drag it with Command.
        let place = "NSStatusItem Preferred Position Atom"
        if UserDefaults.standard.object(forKey: place) == nil { UserDefaults.standard.set(250, forKey: place) }
        bar = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        bar.autosaveName = "Atom"
        bar.isVisible = true
        let picture = NSImage(systemSymbolName: "atom", accessibilityDescription: "Atom")
        picture?.isTemplate = true
        if let picture { bar.button?.image = picture } else { bar.button?.title = "A" }
        let list = NSMenu()
        for (name, action) in [("Open Atom", #selector(show)), ("Call Atom", #selector(call)), ("Stop everything", #selector(stopEverything))] {
            list.addItem(withTitle: name, action: action, keyEquivalent: "").target = self
        }
        list.addItem(.separator())
        list.addItem(withTitle: "Quit Atom", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        bar.menu = list
    }
    @objc private func call() {
        show()
        web.evaluateJavaScript("startCall(); 1", completionHandler: nil)
    }
    @objc private func stopEverything() {
        show()  // so the owner sees that it stopped
        web.evaluateJavaScript("quiet(); post('/api/stop', { on: true }).then(() => refresh()); 1", completionHandler: nil)
    }

    private func buildMenu() {
        func menu(_ title: String, _ items: [(String, Selector, String)]) -> NSMenuItem {
            let top = NSMenuItem(), list = NSMenu(title: title)
            for (name, action, key) in items { list.addItem(withTitle: name, action: action, keyEquivalent: key) }
            top.submenu = list
            return top
        }
        let bar = NSMenu()
        bar.addItem(menu("Atom", [("Hide Atom", #selector(NSApplication.hide(_:)), "h"), ("Quit Atom", #selector(NSApplication.terminate(_:)), "q")]))
        bar.addItem(menu("Edit", [("Undo", Selector(("undo:")), "z"), ("Redo", Selector(("redo:")), "Z"), ("Cut", #selector(NSText.cut(_:)), "x"),
                                  ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"),
                                  ("Select All", #selector(NSText.selectAll(_:)), "a")]))
        bar.addItem(menu("Window", [("Close", #selector(NSWindow.performClose(_:)), "w"), ("Minimise", #selector(NSWindow.performMiniaturize(_:)), "m")]))
        NSApp.mainMenu = bar
    }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
