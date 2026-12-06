// 怪物彈珠指揮艙：把 web_console.py 包成 Mac App。
// 啟動時若 127.0.0.1:8765 沒有在跑，就自己開 web_console.py；結束時只關掉自己開的、
// 而且沒有刷關在跑的伺服器。網頁要求「選路線」時，Dock 圖示會跳動提醒。
import AppKit
import WebKit

let PROJECT = ProcessInfo.processInfo.environment["MS_PROJECT_DIR"]
    ?? "/Users/Openclaw/Documents/05_iphone use/games/monster-strike"
let PORT = ProcessInfo.processInfo.environment["MS_CONSOLE_PORT"] ?? "8765"
let BASE_URL = URL(string: "http://127.0.0.1:\(PORT)/")!
// GUI apps get a minimal PATH; use the same interpreter as the terminal (has PIL/numpy)
// and make Homebrew tools (tesseract, ffmpeg) visible to the server and the farm it spawns.
let PYTHON_CANDIDATES = ["/usr/local/bin/python3", "/opt/homebrew/bin/python3", "/usr/bin/python3"]
let EXTRA_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

func httpGet(_ path: String, timeout: TimeInterval = 1.0) -> Data? {
    var req = URLRequest(url: URL(string: path, relativeTo: BASE_URL)!)
    req.timeoutInterval = timeout
    let sem = DispatchSemaphore(value: 0)
    var out: Data?
    URLSession.shared.dataTask(with: req) { data, resp, _ in
        if let r = resp as? HTTPURLResponse, r.statusCode == 200 { out = data }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + timeout + 0.5)
    return out
}

func serverUp() -> Bool { httpGet("api/config") != nil }

func farmRunning() -> Bool {
    guard let d = httpGet("api/telemetry", timeout: 2),
          let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
          let st = j["storage"] as? [String: Any] else { return false }
    return (st["farm_running"] as? Bool) ?? false
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    var status: NSTextField!

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "attention")
        cfg.websiteDataStore = .default()
        web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1320, height: 940),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "怪物彈珠指揮艙"
        window.minSize = NSSize(width: 820, height: 640)
        window.backgroundColor = NSColor(red: 0.969, green: 0.965, blue: 0.953, alpha: 1)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("MSConsoleWindow")
        window.makeKeyAndOrderFront(nil)

        status = NSTextField(labelWithString: "啟動指揮艙伺服器中…")
        status.font = .systemFont(ofSize: 14)
        status.textColor = .secondaryLabelColor
        status.frame = NSRect(x: 24, y: 24, width: 900, height: 24)
        web.addSubview(status)

        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.global().async { self.ensureServerThenLoad() }
    }

    func ensureServerThenLoad() {
        if !serverUp() { startServer() }
        for i in 0..<240 {
            if i == 12 {
                DispatchQueue.main.async {
                    self.status.stringValue = "等待伺服器…若 macOS 詢問「存取『文件』檔案夾」，請按「允許」（只需一次）"
                }
            }
            if serverUp() {
                DispatchQueue.main.async {
                    self.status.removeFromSuperview()
                    self.web.load(URLRequest(url: BASE_URL))
                }
                return
            }
            Thread.sleep(forTimeInterval: 0.25)
        }
        DispatchQueue.main.async {
            self.status.stringValue = "伺服器沒有啟動。請看 ~/Library/Logs/MSConsole.log"
            self.status.textColor = .systemRed
        }
    }

    func startServer() {
        let fm = FileManager.default
        guard let py = PYTHON_CANDIDATES.first(where: { fm.isExecutableFile(atPath: $0) }) else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: py)
        p.arguments = ["web_console.py"]
        p.currentDirectoryURL = URL(fileURLWithPath: PROJECT)
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = EXTRA_PATH
        env["MS_CONSOLE_PORT"] = PORT
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env
        let logURL = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/MSConsole.log")
        if !fm.fileExists(atPath: logURL.path) { fm.createFile(atPath: logURL.path, contents: nil) }
        if let h = try? FileHandle(forWritingTo: logURL) {
            h.seekToEndOfFile()
            p.standardOutput = h
            p.standardError = h
        }
        do { try p.run(); server = p } catch { NSLog("server start failed: \(error)") }
    }

    // Page asks for attention (semi-auto wants a route choice).
    func userContentController(_ uc: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.name == "attention" {
            NSApp.requestUserAttention(.criticalRequest)
            NSApp.dockTile.badgeLabel = "選"
            DispatchQueue.main.asyncAfter(deadline: .now() + 8) { NSApp.dockTile.badgeLabel = nil }
        }
    }

    // Links that leave the console open in the default browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = action.request.url, action.navigationType == .linkActivated, u.host != "127.0.0.1" {
            NSWorkspace.shared.open(u)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    // Focus the page so the 1/2/3 keys work without clicking first.
    func webView(_ webView: WKWebView, didFinish nav: WKNavigation!) { window.makeFirstResponder(web) }

    func webView(_ webView: WKWebView, didFail nav: WKNavigation!, withError error: Error) { retryLoad() }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation nav: WKNavigation!, withError error: Error) { retryLoad() }
    func retryLoad() {
        DispatchQueue.global().asyncAfter(deadline: .now() + 2) { self.ensureServerThenLoad() }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ note: Notification) {
        // Only stop a server this app started, and never while a farm is running
        // (the farm was spawned by the server and keeps running on its own anyway).
        if let p = server, p.isRunning, !farmRunning() { p.terminate() }
    }

    @objc func reload() { web.reload() }
    @objc func openProject() { NSWorkspace.shared.open(URL(fileURLWithPath: PROJECT)) }
    @objc func openLog() {
        NSWorkspace.shared.open(URL(fileURLWithPath: PROJECT).appendingPathComponent("farm.log"))
    }

    func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem(); main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "隱藏指揮艙", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "結束指揮艙", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem(); main.addItem(editItem)
        let edit = NSMenu(title: "編輯")
        edit.addItem(withTitle: "拷貝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "貼上", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "全選", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        let viewItem = NSMenuItem(); main.addItem(viewItem)
        let view = NSMenu(title: "顯示")
        view.addItem(withTitle: "重新整理", action: #selector(reload), keyEquivalent: "r").target = self
        view.addItem(withTitle: "打開專案資料夾", action: #selector(openProject), keyEquivalent: "").target = self
        view.addItem(withTitle: "打開 farm.log", action: #selector(openLog), keyEquivalent: "l").target = self
        viewItem.submenu = view

        let winItem = NSMenuItem(); main.addItem(winItem)
        let win = NSMenu(title: "視窗")
        win.addItem(withTitle: "縮到 Dock", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: "關閉視窗", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winItem.submenu = win
        NSApp.mainMenu = main
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
