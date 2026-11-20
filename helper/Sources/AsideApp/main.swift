// Aside.app: a menu-bar launcher. Opening the app starts Aside (run.sh) in the background;
// "Quit Aside" in the menu-bar icon stops it. Opening the app again while it runs shows the
// panel. Permissions (Screen Recording, Microphone) belong to Aside.app, since it is the
// responsible process for everything it starts.
import AppKit
import AVFoundation
import Foundation

let home = NSHomeDirectory()
let repo: String = {
    if let r = ProcessInfo.processInfo.environment["ASIDE_REPO"], !r.isEmpty { return r }
    if let r = Bundle.main.object(forInfoDictionaryKey: "AsideRepo") as? String, !r.isEmpty { return r }
    return home + "/Documents/repos/aside"
}()
let logDir = home + "/Library/Logs/Aside"
let logPath = logDir + "/aside.log"

/// `[server] port = N` from config.toml (falls back to the example, then 8765).
func configPort() -> Int {
    for name in ["config.toml", "config.example.toml"] {
        guard let text = try? String(contentsOfFile: repo + "/" + name, encoding: .utf8) else { continue }
        var inServer = false
        for raw in text.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("[") { inServer = line.hasPrefix("[server]"); continue }
            guard inServer, line.hasPrefix("port"), let eq = line.firstIndex(of: "=") else { continue }
            let v = line[line.index(after: eq)...].split(separator: "#").first ?? ""
            if let n = Int(v.trimmingCharacters(in: .whitespaces)) { return n }
        }
    }
    return 8765
}

func childEnvironment() -> [String: String] {
    var env = ProcessInfo.processInfo.environment
    // Apps launched from Finder/Spotlight get a bare PATH; uv and swift live in these.
    let extra = ["/opt/homebrew/bin", "/usr/local/bin", home + "/.local/bin", home + "/.cargo/bin",
                 "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    env["PATH"] = (extra + [env["PATH"] ?? ""]).filter { !$0.isEmpty }.joined(separator: ":")
    env["PYTHONUNBUFFERED"] = "1"
    if env["LANG"] == nil { env["LANG"] = "en_US.UTF-8" }
    env["ASIDE_PARENT_PID"] = String(getpid())
    return env
}

func logTail(_ n: Int) -> String {
    guard let s = try? String(contentsOfFile: logPath, encoding: .utf8) else { return "(no log yet)" }
    let lines = s.components(separatedBy: "\n").filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
    return lines.suffix(n).joined(separator: "\n")
}

enum RunState { case stopped, starting, running, external, stopping }

let hotkeyHelp = """
⌃⌥A   Ask: answer what was just said
⌃⌥S   Screen: solve what's on the shared screen
⌃⌥D   Deeper: expand the last answer
⌃⌥X   Clear (fresh topic, forgets follow-ups)
⌃⌥M   Mute / unmute listening
⌃⌥H   Show / hide the panel
⌃⌥↑ ↓  Scroll the answer
⌃⌥← →  Previous / next answer

(⌃ is Control, ⌥ is Option. They work from any app, including Zoom.)
"""

@MainActor
final class Controller: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var item: NSStatusItem!
    var pid: pid_t = 0
    var exitSource: DispatchSourceProcess?
    var state: RunState = .stopped
    var status: [String: Any] = [:]
    var startedAt = Date()
    var quitting = false
    var setupWindow: NSWindow?
    let port = configPort()
    var base: URL { URL(string: "http://127.0.0.1:\(port)")! }

    // MARK: lifecycle

    func applicationDidFinishLaunching(_ note: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let menu = NSMenu()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        hideFromCapture()
        updateIcon()
        Timer.scheduledTimer(withTimeInterval: 1.5, repeats: true) { _ in
            Task { @MainActor in await self.poll() }
        }
        Task { @MainActor in
            if await self.fetchStatus() != nil {
                // Already running (e.g. started from Terminal): just show it.
                self.state = .external
                self.updateIcon()
                await self.post("show")
            } else {
                self.requestPermissions()
                self.start()
            }
        }
    }

    /// Opening Aside again (Spotlight, Finder) while it runs shows the panel.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        switch state {
        case .stopped: start()
        case .running, .external: Task { await post("show") }
        default: break
        }
        return false
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if pid != 0 {
            quitting = true
            stop()
            return .terminateLater  // replied in childExited
        }
        if state == .external {
            Task {
                await post("quit")
                NSApp.reply(toApplicationShouldTerminate: true)
            }
            return .terminateLater
        }
        return .terminateNow
    }

    func applicationWillTerminate(_ note: Notification) {
        if pid != 0 { killpg(pid, SIGTERM) }
    }

    /// Ask for the permissions up front so the macOS prompts name Aside and appear right away.
    func requestPermissions() {
        if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
            AVCaptureDevice.requestAccess(for: .audio) { _ in }
        }
        guard !CGPreflightScreenCaptureAccess() else { return }
        let d = UserDefaults.standard
        if !d.bool(forKey: "askedScreenRecording") {
            d.set(true, forKey: "askedScreenRecording")
            _ = CGRequestScreenCaptureAccess()  // the system prompt (first time only)
            return
        }
        let a = NSAlert()
        a.messageText = "Aside needs Screen Recording"
        a.informativeText = "Without it Aside can't hear the call or see your screen (your own mic still works).\n\nIn System Settings > Privacy & Security > Screen & System Audio Recording, turn on Aside, then quit Aside from its menu-bar icon and open it again."
        a.addButton(withTitle: "Open Settings")
        a.addButton(withTitle: "Not Now")
        if runAlert(a) == .alertFirstButtonReturn { openPrivacy("Privacy_ScreenCapture") }
    }

    func openPrivacy(_ pane: String) {
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)")!)
    }

    @objc func fixScreen() { openPrivacy("Privacy_ScreenCapture") }
    @objc func fixMic() { openPrivacy("Privacy_Microphone") }

    // MARK: child process

    func start() {
        guard pid == 0 else { return }
        let fm = FileManager.default
        try? fm.createDirectory(atPath: logDir, withIntermediateDirectories: true)
        let prev = logDir + "/aside.previous.log"
        try? fm.removeItem(atPath: prev)
        try? fm.moveItem(atPath: logPath, toPath: prev)
        guard fm.fileExists(atPath: repo + "/run.sh") else {
            alert("Can't find Aside", "Expected the Aside folder at \(repo). Rebuild the app with scripts/build-app.sh from the Aside folder.")
            return
        }

        var fa: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&fa)
        posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_addopen(&fa, 1, logPath, O_WRONLY | O_CREAT | O_APPEND, 0o644)
        posix_spawn_file_actions_adddup2(&fa, 1, 2)
        posix_spawn_file_actions_addchdir_np(&fa, repo)
        var attr: posix_spawnattr_t?
        posix_spawnattr_init(&attr)
        // Own process group, so stopping reaches uv, python and the helpers together.
        posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_CLOEXEC_DEFAULT))
        posix_spawnattr_setpgroup(&attr, 0)
        let argv = ["/bin/bash", repo + "/run.sh"]
        let cargv: [UnsafeMutablePointer<CChar>?] = argv.map { strdup($0) } + [nil]
        let cenv: [UnsafeMutablePointer<CChar>?] = childEnvironment().map { strdup("\($0.key)=\($0.value)") } + [nil]
        var child: pid_t = 0
        let rc = posix_spawn(&child, argv[0], &fa, &attr, cargv, cenv)
        cargv.forEach { free($0) }
        cenv.forEach { free($0) }
        posix_spawn_file_actions_destroy(&fa)
        posix_spawnattr_destroy(&attr)
        guard rc == 0 else {
            alert("Couldn't start Aside", "posix_spawn failed: \(String(cString: strerror(rc)))")
            return
        }
        pid = child
        state = .starting
        status = [:]
        startedAt = Date()
        let src = DispatchSource.makeProcessSource(identifier: child, eventMask: .exit, queue: .main)
        src.setEventHandler { [weak self] in MainActor.assumeIsolated { self?.reap() } }
        src.resume()
        exitSource = src
        updateIcon()
    }

    func reap() {
        guard pid != 0 else { return }
        var st: Int32 = 0
        if waitpid(pid, &st, WNOHANG) == pid { childExited(st) }
    }

    func childExited(_ st: Int32) {
        let old = pid
        pid = 0
        exitSource?.cancel()
        exitSource = nil
        killpg(old, SIGTERM)  // any helper left in the group
        let expected = state == .stopping || quitting
        state = .stopped
        status = [:]
        updateIcon()
        if quitting {
            NSApp.reply(toApplicationShouldTerminate: true)
            return
        }
        let code = (st & 0x7f) == 0 ? (st >> 8) & 0xff : -1
        if !expected && code == 0 {
            NSApp.terminate(nil)  // quit from the panel ("Quit Aside" in Settings): the app goes too
            return
        }
        if !expected {
            let a = NSAlert()
            a.messageText = "Aside stopped unexpectedly"
            a.informativeText = "Last lines of the log:\n\n" + logTail(12)
            a.addButton(withTitle: "Restart")
            a.addButton(withTitle: "Open Log")
            a.addButton(withTitle: "Close")
            switch runAlert(a) {
            case .alertFirstButtonReturn: start()
            case .alertSecondButtonReturn: openLog()
            default: break
            }
        }
    }

    func stop() {
        guard pid != 0 else { return }
        state = .stopping
        updateIcon()
        let p = pid
        Task { @MainActor in
            await self.post("quit")  // graceful: saves notes, stops helpers
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            if self.pid == p { killpg(p, SIGTERM) }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if self.pid == p { killpg(p, SIGKILL) }
        }
    }

    // MARK: server

    func fetchStatus() async -> [String: Any]? {
        var req = URLRequest(url: base.appendingPathComponent("status"))
        req.timeoutInterval = 1.0
        guard let (data, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              obj["ok"] as? Bool == true else { return nil }
        return obj
    }

    @discardableResult
    func post(_ action: String) async -> Bool {
        var req = URLRequest(url: base.appendingPathComponent("control/\(action)"))
        req.httpMethod = "POST"
        req.setValue("1", forHTTPHeaderField: "X-Aside")
        req.timeoutInterval = 3
        guard let (_, resp) = try? await URLSession.shared.data(for: req) else { return false }
        return (resp as? HTTPURLResponse)?.statusCode == 200
    }

    func poll() async {
        reap()
        let s = await fetchStatus()
        if state == .stopping { return }
        if pid != 0 {
            if let s { status = s; state = .running } else if state == .running { status = [:] }
        } else {
            if let s { status = s; state = .external } else { status = [:]; state = .stopped }
        }
        updateIcon()
        dumpMenuForTests()
    }

    /// Tests: ASIDE_APP_MENU_DUMP=<file> writes the menu's items there on each poll.
    func dumpMenuForTests() {
        guard let path = ProcessInfo.processInfo.environment["ASIDE_APP_MENU_DUMP"] else { return }
        let m = NSMenu()
        menuNeedsUpdate(m)
        let lines = m.items.map { $0.isSeparatorItem ? "---" : ($0.isEnabled ? "" : "(disabled) ") + $0.title }
        try? lines.joined(separator: "\n").write(toFile: path, atomically: true, encoding: .utf8)
    }

    // MARK: UI

    func hideFromCapture() {
        // Keep the menu-bar icon out of screen shares where macOS allows it. On macOS 26 the
        // menu bar draws status items itself (Control Center), so this has no effect there.
        item.button?.window?.sharingType = .none
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
            self?.item.button?.window?.sharingType = .none
        }
    }

    var ready: Bool { status["stt_ready"] as? Bool == true }
    var muted: Bool { status["muted"] as? Bool == true }

    func updateIcon() {
        let symbol: String, tip: String
        switch state {
        case .running, .external:
            if !ready { symbol = "ellipsis.bubble"; tip = "Aside: loading speech model" }
            else if muted { symbol = "mic.slash"; tip = "Aside: running, listening muted" }
            else { symbol = "text.bubble"; tip = "Aside: running" }
        case .starting: symbol = "ellipsis.bubble"; tip = "Aside: starting"
        case .stopping: symbol = "ellipsis.bubble"; tip = "Aside: stopping"
        case .stopped: symbol = "exclamationmark.bubble"; tip = "Aside: stopped"
        }
        let img = NSImage(systemSymbolName: symbol, accessibilityDescription: tip)
        img?.isTemplate = true
        item.button?.image = img
        item.button?.toolTip = tip
        item.button?.appearsDisabled = (state == .starting || state == .stopping)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        func add(_ title: String, _ action: Selector?, key: String = "", mods: NSEvent.ModifierFlags = [.command],
                 enabled: Bool = true) {
            let mi = NSMenuItem(title: title, action: action, keyEquivalent: key)
            mi.keyEquivalentModifierMask = mods
            mi.target = self
            mi.isEnabled = enabled && action != nil
            menu.addItem(mi)
        }
        let headline: String
        switch state {
        case .running: headline = ready ? "Aside is running" : "Aside is starting (loading speech model)…"
        case .external: headline = "Aside is running (started from Terminal)"
        case .starting: headline = Date().timeIntervalSince(startedAt) > 20
            ? "Aside is starting… (first run can take a few minutes)" : "Aside is starting…"
        case .stopping: headline = "Aside is stopping…"
        case .stopped: headline = "Aside is stopped"
        }
        add(headline, nil, enabled: false)
        if !CGPreflightScreenCaptureAccess() {
            add("⚠︎ Turn On Screen Recording… (then reopen Aside)", #selector(fixScreen), mods: [])
        }
        if AVCaptureDevice.authorizationStatus(for: .audio) == .denied {
            add("⚠︎ Turn On Microphone…", #selector(fixMic), mods: [])
        }
        if state == .running || state == .external {
            var parts: [String] = []
            if let l = status["listening"] as? [String: Bool] {
                parts.append("call " + ((l["them"] ?? false) ? "on" : "off"))
                parts.append("mic " + ((l["me"] ?? false) ? "on" : "off"))
            }
            if muted { parts = ["listening muted (⌃⌥M)"] }
            if let t = status["today_usd"] as? Double { parts.append(String(format: "today $%.2f", t)) }
            if !parts.isEmpty { add(parts.joined(separator: " · "), nil, enabled: false) }
        }
        menu.addItem(.separator())
        if state == .running || state == .external {
            if status["overlay"] as? Bool == true {
                add("Show / Hide Panel", #selector(togglePanel), key: "h", mods: [.control, .option])
            }
            add("Open Window", #selector(openWindow))
        }
        if state == .stopped {
            add("Start Aside", #selector(startAction))
        } else if state != .stopping {
            add("Restart Aside", #selector(restartAction))
        }
        menu.addItem(.separator())
        add("Hotkeys…", #selector(showHotkeys))
        add("About Me Files (profile)…", #selector(openProfile))
        add("Session Notes…", #selector(openNotes))
        add("Check Setup…", #selector(checkSetup))
        add("Open Log", #selector(openLog))
        menu.addItem(.separator())
        add("Quit Aside", #selector(quitAction), key: "q")
    }

    @objc func togglePanel() { Task { await post("toggle_overlay") } }
    @objc func openWindow() { Task { await post("window") } }
    @objc func startAction() { start() }
    @objc func quitAction() { NSApp.terminate(nil) }

    @objc func restartAction() {
        if state == .external {
            Task {
                await self.post("quit")
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                self.state = .stopped
                self.start()
            }
            return
        }
        guard pid != 0 else { start(); return }
        let p = pid
        stop()
        Task { @MainActor in
            while self.pid == p { try? await Task.sleep(nanoseconds: 200_000_000) }
            self.start()
        }
    }

    @objc func showHotkeys() {
        let a = NSAlert()
        a.messageText = "Aside hotkeys"
        a.informativeText = hotkeyHelp
        a.addButton(withTitle: "OK")
        _ = runAlert(a)
    }

    @objc func openProfile() {
        let dir = repo + "/profile"
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(URL(fileURLWithPath: dir))
    }

    @objc func openNotes() {
        let dir = repo + "/sessions"
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(URL(fileURLWithPath: dir))
    }

    @objc func openLog() {
        if !FileManager.default.fileExists(atPath: logPath) {
            try? FileManager.default.createDirectory(atPath: logDir, withIntermediateDirectories: true)
            FileManager.default.createFile(atPath: logPath, contents: Data())
        }
        NSWorkspace.shared.open(URL(fileURLWithPath: logPath))
    }

    /// Runs `run.sh --selftest` from the app, so it checks the app's own permissions.
    @objc func checkSetup() {
        let text = showTextWindow(title: "Aside setup check", body: "Checking… (takes a few seconds)\n")
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [repo + "/run.sh", "--selftest"]
        p.currentDirectoryURL = URL(fileURLWithPath: repo)
        p.environment = childEnvironment()
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        p.standardInput = FileHandle.nullDevice
        do { try p.run() } catch {
            text.string = "Couldn't run the setup check: \(error)"
            return
        }
        DispatchQueue.global().async {
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            let out = String(decoding: data, as: UTF8.self)
            DispatchQueue.main.async { text.string = out.isEmpty ? "(no output)" : out }
        }
    }

    func showTextWindow(title: String, body: String) -> NSTextView {
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 520),
                         styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        w.title = title
        w.isReleasedWhenClosed = false
        w.sharingType = .none
        let scroll = NSScrollView(frame: w.contentView!.bounds)
        scroll.autoresizingMask = [.width, .height]
        scroll.hasVerticalScroller = true
        let tv = NSTextView(frame: scroll.bounds)
        tv.autoresizingMask = [.width]
        tv.isEditable = false
        tv.font = .monospacedSystemFont(ofSize: 13, weight: .regular)
        tv.textContainerInset = NSSize(width: 10, height: 10)
        tv.string = body
        scroll.documentView = tv
        w.contentView?.addSubview(scroll)
        w.center()
        setupWindow = w
        NSApp.activate(ignoringOtherApps: true)
        w.makeKeyAndOrderFront(nil)
        return tv
    }

    func runAlert(_ a: NSAlert) -> NSApplication.ModalResponse {
        a.window.sharingType = .none
        NSApp.activate(ignoringOtherApps: true)
        return a.runModal()
    }

    func alert(_ title: String, _ body: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = body
        _ = runAlert(a)
    }
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let controller = Controller()
    app.delegate = controller
    withExtendedLifetime(controller) { app.run() }
}
