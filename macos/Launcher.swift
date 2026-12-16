// Mindspace.app: starts the Mindspace server (start.sh, next to this app) and opens the workspace in
// your browser. Its real job is to be the app macOS asks about. Permissions (Accessibility, Screen
// Recording, Input Monitoring, Calendars, Reminders) then belong to Mindspace, not to Terminal or
// whatever you'd otherwise start it from. Calendar and Reminders access needs this: since macOS 14 only
// an app that says why it wants them can ask.
//
// The server runs as a child process (never exec'd in place), because macOS judges a child by the app
// that started it. Quit Mindspace (⌘Q) to stop the server; click the Dock icon to open the workspace again.

import Cocoa

let port: UInt16 = 8790
let workspace = URL(string: "http://127.0.0.1:\(port)")!

func serverIsUp() -> Bool {
    let fd = socket(AF_INET, SOCK_STREAM, 0)
    guard fd >= 0 else { return false }
    defer { close(fd) }
    var addr = sockaddr_in()
    addr.sin_family = sa_family_t(AF_INET)
    addr.sin_port = port.bigEndian
    addr.sin_addr.s_addr = inet_addr("127.0.0.1")
    return withUnsafePointer(to: &addr) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var server: Process?
    var quitting = false
    let folder = Bundle.main.bundleURL.deletingLastPathComponent()

    func applicationDidFinishLaunching(_ note: Notification) {
        if serverIsUp() {   // already running (say, from a terminal): just show it
            openWorkspace()
            return
        }
        let start = folder.appendingPathComponent("start.sh")
        guard FileManager.default.isExecutableFile(atPath: start.path) else {
            fail("Mindspace.app needs to stay in the Mindspace folder, next to start.sh.")
            return
        }
        let logURL = folder.appendingPathComponent("data/mindspace.log")
        try? FileManager.default.createDirectory(at: logURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        let log = try? FileHandle(forWritingTo: logURL)

        let p = Process()
        p.executableURL = start
        p.currentDirectoryURL = folder
        var env = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        // Apps opened from Finder get a bare PATH; add the usual homes of uv and Homebrew.
        env["PATH"] = ["\(home)/.local/bin", "\(home)/.cargo/bin", "/opt/homebrew/bin", "/usr/local/bin",
                       env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"].joined(separator: ":")
        p.environment = env
        p.standardOutput = log
        p.standardError = log
        p.terminationHandler = { proc in
            DispatchQueue.main.async {
                if !self.quitting {
                    self.fail("Mindspace stopped (exit code \(proc.terminationStatus)). What happened is in data/mindspace.log.")
                }
            }
        }
        do { try p.run() } catch {
            fail("Couldn't start Mindspace: \(error.localizedDescription)")
            return
        }
        server = p
        DispatchQueue.global().async {
            for _ in 0..<480 {   // the first start installs packages, so allow two minutes
                if serverIsUp() {
                    DispatchQueue.main.async { self.openWorkspace() }
                    return
                }
                if !p.isRunning { return }
                usleep(250_000)
            }
        }
    }

    @objc func openWorkspace() {
        NSWorkspace.shared.open(workspace)
    }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool {
        openWorkspace()
        return false
    }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        guard let p = server, p.isRunning else { return }
        p.interrupt()   // like Ctrl-C: the server closes its browser and voice cleanly
        let deadline = Date().addingTimeInterval(8)
        while p.isRunning && Date() < deadline { usleep(100_000) }
        if p.isRunning { p.terminate() }
    }

    func fail(_ message: String) {
        quitting = true
        let alert = NSAlert()
        alert.messageText = "Mindspace"
        alert.informativeText = message
        NSApp.activate()
        alert.runModal()
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate

let mainMenu = NSMenu()
let appItem = NSMenuItem()
mainMenu.addItem(appItem)
let appMenu = NSMenu()
appMenu.addItem(withTitle: "Open Workspace", action: #selector(AppDelegate.openWorkspace), keyEquivalent: "o")
appMenu.addItem(.separator())
appMenu.addItem(withTitle: "Quit Mindspace", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
appItem.submenu = appMenu
app.mainMenu = mainMenu

app.setActivationPolicy(.regular)
app.run()
