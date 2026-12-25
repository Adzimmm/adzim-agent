// The Agent's timer in the Mac's menu bar: the running time while it works, then how it ended. What agent_tray.py is
// on the Windows taskbar.
//
//   agent-menubar --app <title> --pid <the app's pid> [--secs <seconds so far>]
//
// The panel (adzim-agent/src/alert.rs) starts one for each run and keeps its input open. One line comes when the run
// ends: {"end": "done"|"failed"|"question", "text": "Done in 1:24"}. The input closing means the timer must go: Stop,
// the next run, or the app closed or killed.
//
// The end stays until the app is in front, or the timer is clicked (which brings the app there); when the app is in
// front already, for SEEN seconds. No Dock icon, never takes the keys. Built by each app's make_app.sh with swiftc.
import AppKit

let SEEN: TimeInterval = 5

func arg(_ name: String) -> String? {
    let a = CommandLine.arguments
    guard let i = a.firstIndex(of: name), i + 1 < a.count else { return nil }
    return a[i + 1]
}

/// "0:07", "12:34", "1:02:03", as the panel shows it
func clock(_ secs: TimeInterval) -> String {
    let s = max(0, Int(secs))
    let (h, m, r) = (s / 3600, s / 60 % 60, s % 60)
    return h > 0 ? String(format: "%d:%02d:%02d", h, m, r) : String(format: "%d:%02d", m, r)
}

final class MenuBarTimer: NSObject {
    let app: String
    let pid: pid_t
    let start: Date
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    var tick: Timer?
    var ended = false

    init(app: String, pid: pid_t, secs: TimeInterval) {
        self.app = app
        self.pid = pid
        start = Date(timeIntervalSinceNow: -secs)
        super.init()
        if let b = item.button {
            b.target = self
            b.action = #selector(clicked)
            b.imagePosition = .imageLeading
            b.toolTip = "\(app): the Agent is working. Click to show \(app)"
        }
        show(symbol: "timer", color: nil, text: clock(-start.timeIntervalSinceNow))
        let t = Timer(timeInterval: 1, repeats: true) { [weak self] _ in self?.update() }
        RunLoop.main.add(t, forMode: .common)
        tick = t
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(activated(_:)), name: NSWorkspace.didActivateApplicationNotification, object: nil)
        // the app gone means the timer goes too
        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            guard let self else { return }
            if NSRunningApplication(processIdentifier: self.pid) == nil && kill(self.pid, 0) != 0 { exit(0) }
        }
    }

    func show(symbol: String, color: NSColor?, text: String) {
        guard let b = item.button else { return }
        let font = NSFont.monospacedDigitSystemFont(ofSize: NSFont.systemFontSize, weight: .regular)
        if var image = NSImage(systemSymbolName: symbol, accessibilityDescription: text) {
            if let color, #available(macOS 12.0, *) {
                image = image.withSymbolConfiguration(.init(paletteColors: [.white, color])) ?? image
                image.isTemplate = false
            } else {
                image.isTemplate = true
            }
            b.image = image
        }
        b.attributedTitle = NSAttributedString(string: " " + text, attributes: [.font: font])
    }

    func update() {
        if !ended { show(symbol: "timer", color: nil, text: clock(-start.timeIntervalSinceNow)) }
    }

    func end(_ word: String, _ text: String) {
        ended = true
        tick?.invalidate()
        switch word {
        case "failed": show(symbol: "xmark.octagon.fill", color: .systemRed, text: text)
        case "question": show(symbol: "questionmark.bubble.fill", color: .systemOrange, text: text)
        default: show(symbol: "checkmark.circle.fill", color: .systemGreen, text: text)
        }
        item.button?.toolTip = "\(app): \(text). Click to show \(app)"
        if appInFront() { goSoon() }
    }

    func appInFront() -> Bool { NSWorkspace.shared.frontmostApplication?.processIdentifier == pid }

    func goSoon() { DispatchQueue.main.asyncAfter(deadline: .now() + SEEN) { exit(0) } }

    @objc func activated(_ note: Notification) {
        let a = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
        if ended && a?.processIdentifier == pid { goSoon() }
    }

    @objc func clicked() {
        NSRunningApplication(processIdentifier: pid)?.activate(options: [])
        if ended { exit(0) }
    }
}

guard let app = arg("--app"), let pidText = arg("--pid"), let pid = pid_t(pidText) else {
    FileHandle.standardError.write("usage: agent-menubar --app <title> --pid <pid> [--secs <seconds>]\n".data(using: .utf8)!)
    exit(2)
}
let secs = TimeInterval(arg("--secs") ?? "0") ?? 0

NSApplication.shared.setActivationPolicy(.accessory)
let timer = MenuBarTimer(app: app, pid: pid, secs: secs)

// the panel's lines; the input closing ends the timer
Thread.detachNewThread {
    while let line = readLine() {
        guard let data = line.data(using: .utf8),
              let o = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let word = o["end"] as? String else { continue }
        let text = o["text"] as? String ?? word
        DispatchQueue.main.async { timer.end(word, text) }
    }
    DispatchQueue.main.async { exit(0) }
}
NSApplication.shared.run()
