import AppKit
import WebKit
import UniformTypeIdentifiers
import ApplicationServices

@MainActor
final class Live: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var island: Island!
    var pendingEntry: Task<Void,Never>?
    var window: NSWindow!
    var view: WKWebView!
    var desks: [Seat:DeskWindow] = [:]
    let deskFollow = DeskFollow()
    var leftOfficeAt: TimeInterval = -.infinity
    var backend: Process?
    var launching = false
    var terminating = false
    var lastRecovery: Date?
    private var lastWebRecovery: Date?
    let root = URL(fileURLWithPath: Bundle.main.object(forInfoDictionaryKey:"ProjectPath") as! String)
    #if ISLAND_CHECK
    let url = URL(string: "http://127.0.0.1:18766/")!
    #else
    let url = URL(string: "http://127.0.0.1:8766/")!
    #endif

    func applicationDidFinishLaunching(_ notification: Notification) {
        #if !ISLAND_CHECK
        refreshMacAccess()
        #endif
        let bar = NSMenu()
        let main = NSMenu()
        main.addItem(withTitle:"Доступ к экрану…", action:#selector(openScreenAccess), keyEquivalent:"").target=self
        main.addItem(withTitle:"Управление Mac…", action:#selector(openMacAccess), keyEquivalent:"").target=self
        main.addItem(.separator())
        main.addItem(withTitle:"Завершить Lumo Live", action:#selector(NSApplication.terminate(_:)), keyEquivalent:"q")
        let first = NSMenuItem(); first.submenu = main; bar.addItem(first)
        let edit = NSMenu(title:"Правка")
        for (title,action,key) in [("Отменить","undo:","z"),("Вырезать","cut:","x"),("Копировать","copy:","c"),("Вставить","paste:","v"),("Выделить всё","selectAll:","a")] {
            edit.addItem(withTitle:title,action:Selector(action),keyEquivalent:key)
        }
        let item = NSMenuItem()
        item.submenu = edit
        bar.addItem(item)
        NSApp.mainMenu = bar
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width:1300,height:840)
        window = NSWindow(contentRect:NSRect(x:0,y:0,width:min(screen.width-40,1360),height:min(screen.height-68,850)),styleMask:[.titled,.resizable,.closable,.miniaturizable],backing:.buffered,defer:false)
        window.minSize=NSSize(width:490,height:480)
        window.isReleasedWhenClosed=false
        window.title="Lumo Live"
        window.appearance=NSAppearance(named:.darkAqua)
        view=WKWebView(frame:.zero)
        registerDeskBridge()
        view.navigationDelegate=self
        view.uiDelegate=self
        window.contentView=view
        window.center()
        island=Island(self)
        if !CommandLine.arguments.contains("--background") {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
        }
        view.loadHTMLString("<body style='background:#101115;color:#caf970;font:18px system-ui;padding:40px'>Подключение к Lumo Live…</body>",baseURL:nil)
        #if ISLAND_CHECK
        Task { await self.checkPanel() }
        #else
        Task { await launch() }
        #endif
    }

    @objc func openScreenAccess() {
        NSWorkspace.shared.open(URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture")!)
    }

    @objc func openMacAccess() {
        NSWorkspace.shared.open(URL(string:"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
    }

    func refreshMacAccess() {
        // Read-only checks in the identity of this signed application.
        UserDefaults.standard.set(["screen":CGPreflightScreenCaptureAccess(),
                                   "accessibility":AXIsProcessTrusted()],forKey:"macAccess")
    }

    func applicationDidBecomeActive(_ notification: Notification) {
        #if !ISLAND_CHECK
        refreshMacAccess()
        #endif
    }

    func applicationDidResignActive(_ notification: Notification) {
        leftOfficeAt = ProcessInfo.processInfo.systemUptime
        let previous = leftOfficeAt
        // A programmatic switch (including opening a tool) is not a dismissal.
        Task { @MainActor in
            try? await Task.sleep(nanoseconds:250_000_000)
            if previous == leftOfficeAt && !NSApp.isActive && !terminating { followSteps([]) }
        }
    }

    func outsideDeskClick() {
        guard NSApp.isActive || ProcessInfo.processInfo.systemUptime-leftOfficeAt < 0.25 else {return}
        leaveDesks(for:nil)
    }

    func enterOffice(_ route:String, fromKeyboard:Bool, transfer:String="") {
        if window.isMiniaturized { window.deminiaturize(nil) }
        NSApp.unhide(nil)
        NSApp.activate(ignoringOtherApps:true)
        window.makeKeyAndOrderFront(nil)
        pendingEntry?.cancel()
        pendingEntry=Task {
            #if !ISLAND_CHECK
            if !launching && backend?.isRunning != true {
                if !(await ready()) && !Task.isCancelled { await launch() }
            }
            #endif
            for _ in 0..<120 {
                if Task.isCancelled {return}
                if route=="draft" && island.draft != transfer {return}
                if view.url == url,
                   let state=try? await view.callAsyncJavaScript(
                       "return window.enterFromIsland?.(route,transfer) ?? 'loading'",
                       arguments:["route":route,"transfer":route=="draft" ? transfer : ""], in:nil, contentWorld:.page) as? String,
                   state != "loading" {
                    if Task.isCancelled {return}
                    if state=="dialog" { window.title="Lumo Live · Сначала закройте открытое окно" }
                    else {
                        window.title="Lumo Live"
                        if route=="draft" && state=="stored" && !transfer.isEmpty && island.draft==transfer {
                            island.draft=""
                        }
                        if fromKeyboard && route=="office" && state=="office" {
                            await confirmVisibleOffice()
                        }
                    }
                    return
                }
                try? await Task.sleep(nanoseconds:150_000_000)
            }
            window.title="Lumo Live · Офис пока недоступен"
        }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard !terminating,webView===view,webView.url==url || webView.url==nil else {return}
        // A renderer exit is independent of the Python office. Recover the
        // document without restarting a task or running a form submission.
        if let last=lastWebRecovery, Date().timeIntervalSince(last)<30 {
            window.title="Lumo Live · Не удалось восстановить экран"
            return
        }
        lastWebRecovery=Date()
        webView.load(URLRequest(url:url,cachePolicy:.reloadIgnoringLocalCacheData))
    }

    // Only observe readiness. Replaying a navigation here would interrupt a
    // person already interacting with the floor or with an open editor.
    private func confirmVisibleOffice() async {
        for _ in 0..<32 {
            try? await Task.sleep(nanoseconds:100_000_000)
            guard !Task.isCancelled,window.isVisible,!window.isMiniaturized,view.url==url else {return}
            if window.isKeyWindow, window.occlusionState.contains(.visible),
               let visible=try? await view.evaluateJavaScript("window.islandOfficeVisible?.() === true") as? Bool,
               visible, !Task.isCancelled, window.isKeyWindow, view.url==url {
                UserDefaults.standard.set(Date(),forKey:"verifiedCommandOffice")
                return
            }
        }
    }

    func ready() async -> Bool {
        var req = URLRequest(url:url,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:1)
        req.httpMethod="GET"
        guard let (bytes,_) = try? await URLSession.shared.data(for:req) else {return false}
        return String(decoding: bytes.prefix(500),as:UTF8.self).contains("<title>Lumo Live</title>")
    }

    func launch() async {
        guard !launching else { return }
        launching = true
        defer { launching = false }
        if !(await ready()) {
            let process = Process()
            process.currentDirectoryURL=root
            process.executableURL=URL(fileURLWithPath:"/bin/zsh")
            process.arguments=[root.appendingPathComponent("Lumo Live.command").path,"--native"]
            process.terminationHandler = { [weak self] child in
                Task { @MainActor in
                    guard let self, !self.terminating, !self.launching,
                          self.backend === child else { return }
                    if let last = self.lastRecovery, Date().timeIntervalSince(last) < 120 { return }
                    self.lastRecovery = Date()
                    try? await Task.sleep(nanoseconds:1_000_000_000)
                    if !self.terminating && self.backend === child { await self.launch() }
                }
            }
            do { try process.run(); backend=process }
            catch { failed(); return }
            for _ in 0..<120 {
                try? await Task.sleep(nanoseconds:500_000_000)
                if await ready() { break }
                if !process.isRunning { break }
            }
        }
        if await ready() {
            if view.url?.host != url.host { view.load(URLRequest(url:url)) }
        }
        else { failed() }
    }
    func saveExport(_ target: URL) async {
        do {
            var request = URLRequest(url:target,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:15)
            let slides = target.pathExtension == "pptx"
            let book = target.pathExtension == "xlsx"
            let mime = book ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : slides ? "application/vnd.openxmlformats-officedocument.presentationml.presentation" : "application/zip"
            request.setValue(mime,forHTTPHeaderField:"Accept")
            let (bytes,response) = try await URLSession.shared.data(for:request)
            guard response.url == target, (response as? HTTPURLResponse)?.statusCode == 200,
                  response.mimeType == mime, bytes.starts(with:[80,75,3,4]) else {
                throw URLError(.badServerResponse)
            }
            let panel = NSSavePanel()
            if book {
                panel.nameFieldStringValue = "Расходы-" + String(target.lastPathComponent.prefix(8)) + ".xlsx"
            } else if target.path.hasPrefix("/lessons/") {
                let student = target.pathComponents.contains("student")
                let audience = student ? "Ученики" : "Учитель"
                let identifier = String(target.pathComponents[2].prefix(8))
                let name = slides ? "Урок-" + target.deletingPathExtension().lastPathComponent : "Все-уроки"
                panel.nameFieldStringValue = "\(name)-\(audience)-\(identifier).\(target.pathExtension)"
            } else {
                let editing = (response as? HTTPURLResponse)?.value(forHTTPHeaderField:"Content-Disposition")?.contains("Lumo-Edit-") == true
                panel.nameFieldStringValue = (editing ? "Монтаж-" : "Lumo-") + String(target.lastPathComponent.prefix(8)) + ".zip"
            }
            panel.allowedContentTypes = [book ? UTType(filenameExtension:"xlsx")! : slides ? UTType(filenameExtension:"pptx")! : .zip]
            guard await panel.beginSheetModal(for:window) == .OK, let file=panel.url else { return }
            try bytes.write(to:file,options:.atomic)
            NSWorkspace.shared.activateFileViewerSelecting([file])
        } catch {
            let alert=NSAlert()
            alert.messageText="Не удалось сохранить файл"
            alert.informativeText="Проверьте доступность исходной версии и папки для сохранения."
            _ = await alert.beginSheetModal(for:window)
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        guard frame.isMainFrame, webView.url == url, frame.request.url == url else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.title = "Документ для сайта или исправленный ролик"
        panel.prompt = "Выбрать файл"
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        let extensions = ["txt", "md", "pptx", "docx", "mp4"]
        panel.allowedContentTypes = extensions.compactMap { UTType(filenameExtension: $0) }
        panel.beginSheetModal(for: window) { response in
            guard response == .OK, let file = panel.url,
                  extensions.contains(file.pathExtension.lowercased()) else {
                completionHandler(nil)
                return
            }
            completionHandler([file])
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let target = navigationAction.request.url else { decisionHandler(.cancel); return }
        if target.absoluteString == "about:blank" { decisionHandler(.allow); return }
        if navigationAction.navigationType == .linkActivated, navigationAction.sourceFrame.isMainFrame,
           webView.url == url, navigationAction.targetFrame == nil,
           target.absoluteString.range(of: #"^https://(edsoo\.ru/rabochie-programmy/|5-rka\.ru/|www\.wikidata\.org/wiki/Special:EntityData/Q2\.json|www\.cbr\.ru/scripts/XML_daily\.asp|github\.com/StartBootstrap/startbootstrap-(shop-homepage|small-business|landing-page)/tree/[a-f0-9]{40}|github\.com/twbs/bootstrap/blob/[a-f0-9]{40}/site/src/assets/examples/(album|blog|pricing)/index\.astro|api\.worldbank\.org/v2/country/WLD/indicator/SP\.POP\.TOTL\?format=json&per_page=10|earthquake\.usgs\.gov/earthquakes/feed/v1\.0/summary/4\.5_day\.geojson|services\.swpc\.noaa\.gov/products/noaa-planetary-k-index\.json)$"#, options:.regularExpression) != nil {
            decisionHandler(.cancel)
            NSWorkspace.shared.open(target)
            return
        }
        let newsHosts = ["www.youtube.com","tilvids.com","www.blender.org","huggingface.co",
                         "trends.google.com","mastodon.social","news.ycombinator.com","www.theverge.com",
                         "www.bbc.co.uk","www.bbc.com","www.creativebloq.com","habr.com"]
        if navigationAction.navigationType == .linkActivated, navigationAction.sourceFrame.isMainFrame,
           webView.url == url, navigationAction.targetFrame == nil, target.scheme == "https",
           target.port == nil, target.user == nil, target.password == nil, newsHosts.contains(target.host ?? "") {
            decisionHandler(.cancel)
            NSWorkspace.shared.open(target)
            return
        }
        guard target.scheme=="http", target.host=="127.0.0.1",target.port==url.port else { decisionHandler(.cancel); return }
        if navigationAction.sourceFrame.isMainFrame && navigationAction.navigationType == .linkActivated &&
            target.path.range(of: "^/(books/[a-f0-9]{32}[.]xlsx|export/[a-f0-9]{32}[.]zip|lessons/[a-f0-9]{32}/((student|teacher)/(all[.]zip|([1-9]|1[0-2])[.]pptx)|([1-9]|1[0-2])[.]pptx))$", options:.regularExpression) != nil {
            decisionHandler(.cancel)
            Task { await saveExport(target) }
            return
        }
        if navigationAction.targetFrame == nil && target.path.range(of: "^/result/[a-f0-9]{32}[.](html|mp4)$", options:.regularExpression) != nil {
            let file = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Lumo Live/Результаты").appendingPathComponent(target.lastPathComponent)
            NSWorkspace.shared.open(file)
            decisionHandler(.cancel)
        } else {decisionHandler(.allow)}
    }
    func failed() {
        let alert=NSAlert()
        alert.messageText="Сервер Lumo Live не запустился"
        alert.informativeText="Откройте Lumo Live.command в папке проекта для диагностики."
        alert.runModal()
        NSApp.terminate(nil)
    }
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool {
        window.makeKeyAndOrderFront(nil)
        Task {
            if !launching && backend?.isRunning != true {
                if !(await ready()) { await launch() }
            }
        }
        return true
    }
    func applicationWillTerminate(_ notification:Notification) {
        terminating = true
        island?.stop()
        for item in Array(desks.values) { item.close() }
        if backend?.isRunning == true { backend?.terminate() }
    }
}
#if !DESK_CHECK
@main struct Launcher { @MainActor static func main() {
let app=NSApplication.shared
let delegate=Live()
app.delegate=delegate
app.setActivationPolicy(.regular)
withExtendedLifetime(delegate) { app.run() }
}}
#endif
