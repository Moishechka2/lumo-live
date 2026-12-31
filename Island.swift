import AppKit
import SwiftUI
import UniformTypeIdentifiers

private let mint = Color(red: 0.56, green: 0.90, blue: 0.80)
private let violet = Color(red: 0.74, green: 0.67, blue: 1)
private let surface = Color(red: 0.09, green: 0.115, blue: 0.16)
private let muted = Color(red: 0.76, green: 0.81, blue: 0.88)

// One surface vocabulary for the panel and detached desks. Keep text above glass.
struct LiveGlass: ViewModifier {
    let radius: CGFloat
    var tint: Color? = nil
    var control = false
    @Environment(\.accessibilityReduceTransparency) private var solid
    @Environment(\.colorSchemeContrast) private var contrast

    @ViewBuilder func body(content: Content) -> some View {
        let shape=RoundedRectangle(cornerRadius:radius,style:.continuous)
        if #available(macOS 26.0,*), !solid, contrast != .increased {
            let glass=Glass.regular.tint(tint)
            content.glassEffect(control ? glass.interactive() : glass,in:shape)
        } else {
            content.background(shape.fill(tint ?? .clear))
                .background(shape.fill(surface))
                .overlay(shape.strokeBorder(.white.opacity(contrast == .increased ? 0.52 : 0.17),lineWidth:1).allowsHitTesting(false))
        }
    }
}

struct LiveBackdrop: View {
    var island=false
    @Environment(\.accessibilityReduceTransparency) private var solid
    var body: some View {
        ZStack {
            LinearGradient(colors:[island ? .black : Color(red:0.065,green:0.115,blue:0.145),
                                   Color(red:0.036,green:0.055,blue:0.092)],startPoint:.top,endPoint:.bottom)
            if !solid {
                RadialGradient(colors:[mint.opacity(island ? 0.16 : 0.15),.clear],center:UnitPoint(x:0.08,y:0.42),startRadius:0,endRadius:310)
                RadialGradient(colors:[violet.opacity(0.20),.clear],center:UnitPoint(x:0.94,y:0.92),startRadius:10,endRadius:330)
                if island {
                    LinearGradient(colors:[.black,.clear],startPoint:.top,endPoint:UnitPoint(x:0.5,y:0.26))
                }
            }
        }.allowsHitTesting(false)
    }
}

struct Pulse: Decodable, Equatable {
    struct Item: Decodable, Equatable { let task, state: String }
    struct Link: Decodable, Equatable {
        let id, role, name, question, status: String
        let slot: Int
        var seat: Seat {Seat(id:id,slot:slot,role:role)}
    }
    let links: [Link]
    let id, control, state, task: String
    let releasing: Bool
    let active: [String]
    let pending, queued, staff, today, week, done, total: Int
    var attention: Int {max(0, pending - queued)}
    let recent: [Item]
    let stamp: Double
}

struct DraftPlan: Decodable, Equatable {
    struct Person: Decodable, Equatable {
        let role, name: String
        let focus: String?
        let new: Bool
    }
    struct Checks: Decodable, Equatable {
        let files, tools, missing, notes: [String]
        let label, permission, question: String
        let paused, confirm, codex: Bool
        var issue: Bool { paused || !missing.isEmpty || !question.isEmpty }
    }
    let people: [Person]
    let format: String
    let checks: Checks
}

enum SectionID: String, CaseIterable {
    case notes = "Мысли", agents = "Агенты", music = "Музыка", recap = "Итоги", shelf = "Полка"
    var symbol: String {
        switch self {
        case .notes: return "square.and.pencil"
        case .agents: return "person.2"
        case .music: return "music.note"
        case .recap: return "chart.bar"
        case .shelf: return "tray"
        }
    }
}

final class IslandPanel: NSPanel {
    override var becomesKeyOnlyIfNeeded: Bool { get {false} set {} }
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
    override func cancelOperation(_ sender: Any?) { orderOut(nil) }
}

@MainActor
final class Island: NSObject, ObservableObject, NSWindowDelegate {
    weak var owner: Live?
    @Published var tab: SectionID = .notes
    @Published var draft = UserDefaults.standard.string(forKey:"islandDraft") ?? "" {
        didSet { UserDefaults.standard.set(draft,forKey:"islandDraft"); predict() }
    }
    @Published var message = ""
    @Published var sending = false
    @Published var switching = false
    @Published var plan: DraftPlan?
    @Published var showPlan = false
    private var prediction: Task<Void,Never>?
    private var forecastStamp: TimeInterval = 0
    @Published var dropping = false
    @Published var archive = false
    @Published var pulse: Pulse?
    @Published var files: [URL] = (UserDefaults.standard.stringArray(forKey:"islandShelf") ?? []).map { URL(fileURLWithPath:$0) }
    @Published var player = "Spotify"
    @Published var song = ""
    @Published var keys = 0
    @Published var appearance = 0
    @Published var external: [String:String] = [:]
    @Published var recentNotes: [String] = []
    @Published var pendingFlash = false
    let panel = IslandPanel(contentRect:.zero,styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
    let wing = NSPanel(contentRect:.zero,styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
    let status = NSStatusBar.system.statusItem(withLength:NSStatusItem.variableLength)
    private var gesture = DoubleCommand()
    private var hostedSize = NSSize.zero
    private var hostedInset:CGFloat = 0
    private var startedByKey = false
    private var previousWasGlobal = false
    private var monitors: [Any] = []
    private var timer: Timer?
    private var fetching = false
    private var fetchID = 0
    private var assertion: NSObjectProtocol?
    private var focusReturn: NSRunningApplication?
    private var toast: Task<Void,Never>?
    private var eventDate: Date?
    private var playerBusy = false
    private var screenshots: NSMetadataQuery?
    @Published var collectScreens = false
    #if ISLAND_CHECK
    private let support = URL(fileURLWithPath:Bundle.main.object(forInfoDictionaryKey:"ProjectPath") as! String)
    #else
    private let support = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support")
    #endif
    private var notes: URL { support.appendingPathComponent("Lumo Live/Notes") }
    private var screen: NSScreen? {
        NSScreen.screens.first(where: { $0.frame.contains(NSEvent.mouseLocation) }) ?? NSScreen.main
    }
    init(_ live: Live) {
        owner = live
        super.init()
        for p in [panel,wing] {
            p.isOpaque=false; p.backgroundColor = .clear
            p.level=NSWindow.Level(rawValue:NSWindow.Level.statusBar.rawValue+2)
            p.collectionBehavior=[.canJoinAllSpaces,.fullScreenAuxiliary,.ignoresCycle,.stationary]
            p.hidesOnDeactivate=false; p.isReleasedWhenClosed=false
            p.appearance=NSAppearance(named:.darkAqua)
        }
        panel.delegate=self; panel.title="Чёлка Lumo Live"
        panel.isFloatingPanel=true; panel.hasShadow=true
        wing.hasShadow=false; wing.title="Lumo Live · Статус"
        status.button?.target=self; status.button?.action=#selector(toggle)
        status.button?.toolTip="Lumo Live · дважды ⌘"
        status.button?.image=NSImage(systemSymbolName:"circle.hexagongrid.fill",accessibilityDescription:"Чёлка Lumo Live")
        let m = NSMenuItem(title:"Показать чёлку",action:#selector(toggle),keyEquivalent:"")
        m.target=self; NSApp.mainMenu?.items.first?.submenu?.insertItem(m,at:0)
        let local = NSEvent.addLocalMonitorForEvents(matching:[.flagsChanged,.leftMouseDown,.rightMouseDown,.keyDown]) { [weak self] e in
            guard let self else { return e }
            if e.type == .flagsChanged { self.modifier(e) }
            else if e.type == .keyDown {
                self.gesture.reset()
                if e.keyCode == 53 && self.panel.isVisible { self.dismiss(); return nil }
            } else if self.panel.attachedSheet == nil && e.window !== self.panel && e.window !== self.wing && e.window !== self.status.button?.window {
                // The web view distinguishes project navigation from a return
                // to the work area. Never count clicks on native controls here.
                self.hide()
            }
            return e
        }
        let global = NSEvent.addGlobalMonitorForEvents(matching:[.flagsChanged,.leftMouseDown,.rightMouseDown]) { [weak self] e in
            if e.type == .flagsChanged { self?.modifier(e,global:true) } else {
                if let self, !self.panel.isVisible { self.owner?.outsideDeskClick() }
                self?.hide()
            }
        }
        monitors = [local,global].compactMap{$0}
        NotificationCenter.default.addObserver(self,selector:#selector(position),name:NSApplication.didChangeScreenParametersNotification,object:nil)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector:#selector(position), name:NSWorkspace.activeSpaceDidChangeNotification, object:nil)
        position()
        timer=Timer.scheduledTimer(withTimeInterval:3,repeats:true) { [weak self] _ in
            Task { @MainActor in self?.refresh() }
        }
        timer?.tolerance=0.4
        refresh()

    }

    func stop() {
        prediction?.cancel()
        monitors.forEach(NSEvent.removeMonitor); monitors=[]
        timer?.invalidate(); screenshots?.stop()
        if let assertion { ProcessInfo.processInfo.endActivity(assertion) }
        NSStatusBar.system.removeStatusItem(status)
    }

    func modifier(_ event: NSEvent, global:Bool=false) {
        if previousWasGlobal != global { gesture.reset() }
        previousWasGlobal=global
        let flags=event.modifierFlags
        let hit=gesture.change(code:event.keyCode,down:flags.contains(.command),
              otherModifier:!flags.intersection([.option,.control,.shift,.function]).isEmpty,
              keyCount:CGEventSource.counterForEventType(.combinedSessionState,eventType:.keyDown),
              time:event.timestamp)
        guard hit else { return }
        if panel.isVisible { dismiss() }
        else {
            show(.notes)
            // A shortcut inside Live cannot establish cross-application entry.
            startedByKey=global && panel.isVisible
            UserDefaults.standard.set(Date(),forKey:"lastDoubleCommand")
        }
    }

    @objc func position() {
        guard let s=screen else { return }
        let inset=max(s.safeAreaInsets.top, min(38, s.frame.maxY-s.visibleFrame.maxY), 24)
        let width=min(548,s.frame.width-18), height=min(336,s.frame.height-inset-12)
        panel.setFrame(NSRect(x:s.frame.midX-width/2,y:s.frame.maxY-height-inset,width:width,height:height+inset),display:true)
        let size=NSSize(width:width,height:height+inset)
        if hostedSize != size || hostedInset != inset {
            hostedSize=size
            hostedInset=inset
            panel.contentView=NSHostingView(rootView:IslandView(model:self,top:inset).frame(width:width,height:height+inset))
        }
        if panel.isVisible { wing.orderOut(nil); return }
        let gap=s.safeAreaInsets.top > 0 ? s.frame.width-(s.auxiliaryTopLeftArea?.width ?? 0)-(s.auxiliaryTopRightArea?.width ?? 0) : 0
        let w=min(320,max(0,gap)+76)
        wing.setFrame(NSRect(x:s.frame.midX-w/2,y:s.frame.maxY-inset,width:w,height:inset),display:true)
        wing.contentView=NSHostingView(rootView:Wing(model:self).frame(width:w,height:inset))
        wing.orderFrontRegardless()
    }

    @objc func toggle() {
        if panel.isVisible { dismiss() } else { show(.notes) }
    }
    func show(_ section: SectionID) {
        let opening = !panel.isVisible
        if opening {
            let previous=NSWorkspace.shared.frontmostApplication
            focusReturn = previous?.processIdentifier == ProcessInfo.processInfo.processIdentifier ? nil : previous
        }
        startedByKey=false
        message=""; tab=section; refresh()
        wing.orderOut(nil); position(); wing.orderOut(nil)
        panel.makeKeyAndOrderFront(nil)
        if opening { appearance += 1 }
        if section == .notes { predict() }
        keys += 1
    }
    func hide() {
        startedByKey=false
        guard panel.isVisible else { return }
        prediction?.cancel(); showPlan=false
        panel.orderOut(nil)
        position()
    }
    func dismiss() {
        hide()
        if let app=focusReturn, !app.isTerminated { app.activate(options:[]) }
        focusReturn=nil
    }
    func windowDidResignKey(_ notification: Notification) {
        if !panel.isKeyWindow && !playerBusy && panel.attachedSheet == nil && panel.isVisible { hide() }
    }
    func enter(_ route:String = "office") {
        let fromKeyboard=startedByKey && panel.isVisible && route=="office"
        let transfer=route=="draft" ? draft : ""
        if route=="draft" {
            guard !sending,!transfer.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {return}
            guard transfer.utf16.count<=4096 else {flash("До 4096 символов для переноса в офис");return}
        }
        hide(); focusReturn=nil
        owner?.enterOffice(route, fromKeyboard:fromKeyboard, transfer:transfer)
    }

    func viewDesk(_ link:Pulse.Link) {
        guard let owner, pulse?.links.contains(link)==true else {return}
        hide(); focusReturn=nil
        NSApp.activate(ignoringOtherApps:true)
        owner.pin(link.seat)
    }

    func refresh(force:Bool=false) {
        if !panel.isVisible && !wing.isVisible { position() }
        if panel.isVisible && tab == .agents { readEvents() }
        if panel.isVisible && tab == .notes && !draft.isEmpty &&
            ProcessInfo.processInfo.systemUptime-forecastStamp>24 { predict(keepResult:true) }
        if panel.isVisible && tab == .music && !song.isEmpty { control("read") }
        guard !fetching || force,let url=owner?.url.appendingPathComponent("island") else { return }
        fetching=true
        fetchID += 1
        let currentID=fetchID
        Task {
            let req=URLRequest(url:url,cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:2)
            let data=try? await OfficeHTTP.data(req)
            guard currentID==fetchID else {return}
            fetching=false
            let next=data.flatMap { try? JSONDecoder().decode(Pulse.self,from:$0) }
            guard next != pulse else { return }
            if let next, let prev=pulse, next.attention > prev.attention || (prev.state=="Работа" && next.state != "Работа") {
                flash(next.attention > prev.attention ? "Команда ждёт ответа" : next.state)
                if next.attention > prev.attention { NSSound(named:"Pop")?.play() }
            }
            pulse=next
            status.button?.title=(next?.attention ?? 0)>0 ? " \(next!.attention)" : ""
            if next?.state=="Работа" && assertion==nil {
                assertion=ProcessInfo.processInfo.beginActivity(options:[.idleSystemSleepDisabled],reason:"Работа команды Lumo Live")
            } else if next?.state != "Работа",let current=assertion {
                ProcessInfo.processInfo.endActivity(current); assertion=nil
            }
        }
    }
    func toggleOffice(_ observed:Pulse) {
        guard !switching, let pulse, !pulse.releasing, pulse.id==observed.id,
              pulse.control==observed.control, pulse.state==observed.state,
              !pulse.id.isEmpty, ["Работа","Пауза"].contains(pulse.state),
              let url=owner?.url else {return}
        switching=true
        Task {
            defer {switching=false; refresh(force:true)}
            do {
                let action=pulse.state=="Пауза" ? "resume" : "pause"
                try await OfficeHTTP.command(url, ["id":pulse.id,"control":pulse.control,"action":action])
                flash(action=="pause" ? "Офис на паузе" : "Задача проверена · продолжаю")
            } catch {flash(OfficeHTTP.explain(error))}
        }
    }
    func flash(_ text:String) {
        message=text; pendingFlash=true
        status.button?.toolTip="Lumo Live · "+text
        toast?.cancel()
        toast=Task {
            try? await Task.sleep(nanoseconds:4_000_000_000)
            if !Task.isCancelled { pendingFlash=false; if message==text { message="" } }
        }
    }

    // The local preview route only reads capabilities. It never schedules a run.
    func predict(keepResult:Bool=false) {
        prediction?.cancel()
        if !keepResult { plan=nil; showPlan=false }
        let task=draft.trimmingCharacters(in:.whitespacesAndNewlines)
        forecastStamp=ProcessInfo.processInfo.systemUptime
        guard panel.isVisible, tab == .notes, !archive,
              (3...4096).contains(task.unicodeScalars.count),let url=owner?.url else { return }
        prediction=Task {
            do {
                try await Task.sleep(nanoseconds:330_000_000)
                var req=URLRequest(url:url.appendingPathComponent("staff/preview"),cachePolicy:.reloadIgnoringLocalCacheData,timeoutInterval:3)
                req.httpMethod="POST"
                req.setValue("application/json",forHTTPHeaderField:"Content-Type")
                req.setValue(String(url.absoluteString.dropLast()),forHTTPHeaderField:"Origin")
                req.httpBody=try JSONEncoder().encode(["task":task,"mode":"Swarm","roles":""])
                let data=try await OfficeHTTP.data(req)
                try Task.checkCancellation()
                plan=try JSONDecoder().decode(DraftPlan.self,from:data)
            } catch {
                if !Task.isCancelled { plan=nil; showPlan=false }
            }
        }
    }

    func send() {
        let task=draft.trimmingCharacters(in:.whitespacesAndNewlines)
        guard !task.isEmpty,!sending,let url=owner?.url else { return }
        guard task.unicodeScalars.count<=4096 else { message="До 4096 символов"; return }
        let original=draft
        sending=true; message=""
        Task {
            defer { sending=false }
            do {
                try await OfficeHTTP.command(url, ["action":"enqueue","mode":"Swarm","task":task])
                if draft==original { draft="" }
                refresh(force:true); flash("Мысль принята в офисе")
            } catch { message=OfficeHTTP.explain(error) }
        }
    }

    func chooseMac() {
        guard plan?.checks.codex == true, !sending else {return}
        let body=draft.replacingOccurrences(of:"^\\s*(codex|кодекс)\\s*[:—-]\\s*",with:"",options:[.regularExpression,.caseInsensitive])
        let next="Код на Mac: "+body
        guard next.unicodeScalars.count<=4096 else {flash("Оставьте место для пометки «Код на Mac»");return}
        draft=next
    }

    func saveNote() {
        guard !draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        do {
            try FileManager.default.createDirectory(at:notes,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
            let df=DateFormatter(); df.locale=Locale(identifier:"en_US_POSIX"); df.dateFormat="yyyy-MM-dd"
            let path=notes.appendingPathComponent(df.string(from:Date())+".md")
            var data=FileManager.default.fileExists(atPath:path.path) ? try Data(contentsOf:path) : Data()
            df.dateFormat="HH:mm"
            data.append(Data(("## "+df.string(from:Date())+"\n\n"+draft+"\n\n").utf8))
            try data.write(to:path,options:.atomic)
            draft=""; loadNotes(); flash("Сохранено на Mac")
        } catch { message="Не удалось записать заметку" }
    }
    func loadNotes() {
        recentNotes=((try? FileManager.default.contentsOfDirectory(at:notes,includingPropertiesForKeys:nil)) ?? [])
            .filter{$0.pathExtension=="md"}.sorted{$0.lastPathComponent>$1.lastPathComponent}.prefix(7)
            .compactMap{try? String(contentsOf:$0,encoding:.utf8)}.flatMap{$0.components(separatedBy:"\n\n## ").reversed()}.map{String($0.prefix(240))}
    }
    func revealNotes() {
        let folder=notes
        try? FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        NSWorkspace.shared.open(folder); hide()
    }
    func addFile(_ file:URL) {
        guard file.isFileURL else { return }
        let url=file.standardizedFileURL
        guard !files.contains(url) else { return }
        files.insert(url,at:0); persist()
    }
    func remove(_ file:URL) { files.removeAll{$0==file.standardizedFileURL}; persist() }
    private func persist() { UserDefaults.standard.set(files.map{$0.path},forKey:"islandShelf") }
    func accept(_ providers:[NSItemProvider]) -> Bool {
        for p in providers {
            p.loadDataRepresentation(forTypeIdentifier:UTType.fileURL.identifier) { [weak self] data,_ in
                guard let data,let file=URL(dataRepresentation:data,relativeTo:nil) else { return }
                Task { @MainActor in self?.addFile(file) }
            }
        }
        if !panel.isVisible { show(.shelf) } else { tab = .shelf }
        return !providers.isEmpty
    }
    func watchScreenshots(_ enable:Bool) {
        screenshots?.stop()
        screenshots=nil
        guard enable else {return}
        let since=Date()
        let q=NSMetadataQuery()
        q.searchScopes=[FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Desktop")]
        q.predicate=NSPredicate(format:"kMDItemIsScreenCapture == YES AND kMDItemFSCreationDate > %@",since as NSDate)
        NotificationCenter.default.addObserver(self,selector:#selector(foundScreens),name:.NSMetadataQueryDidUpdate,object:q)
        screenshots=q
        if !q.start() { message="Не удалось включить снимки"; collectScreens=false }
    }
    @objc private func foundScreens(_ note:Notification) {
        guard let added=note.userInfo?[NSMetadataQueryUpdateAddedItemsKey] as? [NSMetadataItem] else { return }
        for item in added {
            if let path=item.value(forAttribute:NSMetadataItemPathKey) as? String { addFile(URL(fileURLWithPath:path)) }
        }
    }
    func readEvents() {
        let path=support.appendingPathComponent("Lumo Live/agent-events.jsonl")
        let stamp=try? path.resourceValues(forKeys:[.contentModificationDateKey]).contentModificationDate
        guard stamp != eventDate, let f=try? FileHandle(forReadingFrom:path) else { return }
        defer { try? f.close() }
        eventDate=stamp
        let size=(try? f.seekToEnd()) ?? 0
        try? f.seek(toOffset:size > 131072 ? size-131072 : 0)
        guard let data=try? f.read(upToCount:131072) else { return }
        var entries=[String:String]()
        for line in data.split(separator:10).reversed() {
            guard let obj=try? JSONSerialization.jsonObject(with:Data(line)) as? [String:Any],
                  let name=obj["lumio_agent"] as? String, entries[name]==nil,
                  let ts=obj["ts"] as? Double, let event=obj["hook_event_name"] as? String,
                  let label=["SessionStart":"Сессия","Stop":"Завершено","SessionEnd":"Выход","StopFailure":"Ошибка","UserPromptSubmit":"Запрос","PreToolUse":"Действие","PostToolUse":"Выполнено","PermissionRequest":"Запрос доступа","Notification":"Уведомление"][event] else {continue}
            entries[name]=label+" · "+Date(timeIntervalSince1970:ts).formatted(.dateTime.day().month().hour().minute())
        }
        external=entries
    }
    func openApp(_ id:String) {
        guard let target=NSWorkspace.shared.urlForApplication(withBundleIdentifier:id) else {
            message="Приложение не установлено"; return
        }
        hide()
        NSWorkspace.shared.openApplication(at:target,configuration:.init())
    }
    var musicID:String { player=="Spotify" ? "com.spotify.client" : "com.apple.Music" }
    func control(_ command:String) {
        guard !playerBusy, ["previous track","playpause","next track","read"].contains(command) else { return }
        let id=musicID
        guard !NSRunningApplication.runningApplications(withBundleIdentifier:id).isEmpty else {
            song=""; message="Откройте плеер"; return
        }
        playerBusy=true
        let action=command=="read" ? "" : command
        let source="""
        with timeout of 3 seconds
        tell application id "\(id)"
          \(action)
          if player state is stopped then return "Нет воспроизведения"
          set mark to "▶  "
          if player state is paused then set mark to "Ⅱ  "
          return mark & (name of current track) & "  ·  " & (artist of current track)
        end tell
        end timeout
        """
        Task {
            let value=await Task.detached {
                var error:NSDictionary?
                return NSAppleScript(source:source)?.executeAndReturnError(&error).stringValue
            }.value
            playerBusy=false
            if musicID==id {
                if let value {
                    if !song.isEmpty && song != value { flash("Трек изменился") }
                    song=value; message=""
                } else { song=""; message="Проверьте доступ к плееру" }
            }
        }
    }
}

private struct Wing: View {
    @ObservedObject var model:Island
    var body: some View {
        HStack {
            Image(systemName:model.song.hasPrefix("▶") ? "waveform" : "person.fill")
                .foregroundStyle(model.pendingFlash ? violet : mint)
            Spacer()
            if let p=model.pulse, p.attention>0 {
                Text(String(p.attention)).font(.system(size:12,weight:.bold,design:.rounded)).foregroundColor(violet)
            } else {
                Circle().fill(model.pulse == nil ? Color.gray : mint).frame(width:7,height:7)
            }
        }
        .padding(.horizontal,12).frame(maxHeight:.infinity)
        .background(.black,in:UnevenRoundedRectangle(bottomLeadingRadius:12,bottomTrailingRadius:12))
        .contentShape(Rectangle()).onTapGesture { model.show(.notes) }
        .onDrop(of:[UTType.fileURL],isTargeted:nil,perform:model.accept)
        .help("Lumo Live · ⌘ ⌘")
    }
}

struct ActionStyle:ButtonStyle {
    var primary=false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration:Configuration) -> some View {
        configuration.label.font(.system(size:12,weight:.semibold))
            .foregroundStyle(configuration.role == .destructive ? Color(red:1,green:0.67,blue:0.64) : primary ? Color.black : Color.white)
            .padding(.horizontal,12).frame(height:31)
            .background(primary ? mint : Color.clear,in:Capsule())
            .modifier(LiveGlass(radius:16,tint:primary ? mint.opacity(0.86) : nil,control:true))
            .contentShape(Capsule())
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.965 : 1)
            .opacity(!enabled ? 0.56 : configuration.isPressed ? 0.80 : 1)
            .animation(reduceMotion ? nil : .spring(duration:0.22,bounce:0.16),value:configuration.isPressed)
    }
}

struct IslandView: View {
    @ObservedObject var model:Island
    let top:CGFloat
    @FocusState private var editing:Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var tabTrack
    private var running:Bool {model.pulse?.state=="Работа"}
    private var codex:Bool {model.draft.range(of:"^\\s*(codex|кодекс)\\s*[:—-]",options:[.regularExpression,.caseInsensitive]) != nil}
    var body:some View {
        VStack(spacing:12) {
            HStack(spacing:9) {
                Image(nsImage:NSApp.applicationIconImage).resizable().frame(width:33,height:33)
                VStack(alignment:.leading,spacing:2) {
                    HStack(spacing:0){Text("Lumo ").bold();Text("Live").foregroundColor(mint).fontWeight(.semibold)}
                    Text(model.pulse.map{"\($0.staff) в офисе  ·  "+$0.state} ?? "Подключение…")
                        .foregroundColor(muted).font(.system(size:11)).lineLimit(1)
                }
                Spacer()
                if let p=model.pulse, running || p.state=="Пауза" {
                    Button {model.toggleOffice(p)} label:{
                        Image(systemName:model.switching || p.releasing ? "hourglass" : running ? "pause.fill" : "play.fill")
                            .frame(width:17,height:20)
                    }.buttonStyle(ActionStyle()).disabled(model.switching || p.releasing)
                        .accessibilityLabel(running ? "Пауза офиса" : "Продолжить работу офиса")
                        .help(running ? "Приостановить офис и освободить Mac" : "Проверить задачу и продолжить")
                }
                if let p=model.pulse,p.attention>0 {
                    Button {model.enter("queue")} label:{Label("\(p.attention)",systemImage:"bubble.left.and.bubble.right.fill")}
                    .foregroundStyle(violet).help("Ожидают внимания")
                }
                Button {model.enter()} label:{Label("В офис",systemImage:"arrow.up.right")}
                    .buttonStyle(ActionStyle(primary:true))
                Button {model.dismiss()} label:{Image(systemName:"xmark").font(.system(size:12,weight:.semibold)).frame(width:30,height:30)}
                    .modifier(LiveGlass(radius:15,control:true)).accessibilityLabel("Свернуть")
                    .foregroundColor(muted).help("Свернуть · Esc")
            }.font(.system(size:16))
            tabs
            Group {
                switch model.tab {
                case .notes: notes
                case .agents: agents
                case .music: music
                case .recap: recap
                case .shelf: shelf
                }
            }.frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
             .animation(reduceMotion ? nil : .easeInOut(duration:0.16),value:model.tab)
            HStack {
                Text(model.message.isEmpty ? (model.tab == .notes ? "⌘ ⌘   Вызвать или свернуть" : "Lumo Live") : model.message)
                    .foregroundColor(model.message.isEmpty ? muted : mint).lineLimit(1)
                Spacer()
                Button("История  ↗"){model.enter("history")}.foregroundStyle(muted)
            }.font(.system(size:11,weight:.medium))
        }
        .buttonStyle(.plain).foregroundColor(.white).padding(.horizontal,18)
        .padding(.top,top+8).padding(.bottom,14)
        .background(LiveBackdrop(island:true))
        .clipShape(UnevenRoundedRectangle(bottomLeadingRadius:26,bottomTrailingRadius:26))
        .overlay {
            UnevenRoundedRectangle(bottomLeadingRadius:26,bottomTrailingRadius:26)
                .strokeBorder(LinearGradient(colors:[.clear,.white.opacity(0.14),.white.opacity(0.21)],startPoint:.top,endPoint:.bottom),lineWidth:0.8)
                .allowsHitTesting(false)
        }
        .overlay { if model.dropping { RoundedRectangle(cornerRadius:24).stroke(mint,lineWidth:2).allowsHitTesting(false) } }
        .onDrop(of:[UTType.fileURL],isTargeted:$model.dropping,perform:model.accept)
        .onChange(of:model.tab) { _,section in
            model.message=""
            if section == .agents {model.readEvents()}
            if section == .notes {model.predict()}
        }
        .onChange(of:model.keys) { _,_ in
            model.archive=false;model.showPlan=false
            editing=model.tab == .notes
            if editing {model.predict()}
        }
        .onAppear {editing=true}
        .keyframeAnimator(initialValue:CGFloat(1),trigger:model.appearance) { [reduceMotion] body,scale in
            body.scaleEffect(reduceMotion ? 1 : scale,anchor:.top)
        } keyframes: { _ in
            MoveKeyframe(CGFloat(0.965))
            SpringKeyframe(CGFloat(1),duration:0.32,spring:.smooth)
        }
        .preferredColorScheme(.dark)
    }
    private var tabs:some View {
            HStack(spacing:2) {
                ForEach(SectionID.allCases,id:\.self) { item in
                    Button {model.tab=item; model.archive=false; model.keys += 1} label:{
                        Label(item.rawValue,systemImage:item.symbol).labelStyle(.titleAndIcon)
                            .font(.system(size:12,weight:.medium)).lineLimit(1)
                            .frame(maxWidth:.infinity,minHeight:31)
                            .foregroundStyle(model.tab==item ? mint : muted)
                            .background {
                                if model.tab==item {
                                    Capsule().fill(mint.opacity(0.16))
                                        .overlay(Capsule().strokeBorder(mint.opacity(0.23)))
                                        .matchedGeometryEffect(id:"tab",in:tabTrack)
                                }
                            }
                            .contentShape(Rectangle())
                    }
                }
            }.padding(3).modifier(LiveGlass(radius:19))
             .animation(reduceMotion ? nil : .spring(duration:0.32,bounce:0.10),value:model.tab)
    }
    @ViewBuilder private var notes:some View {
        VStack(spacing:9) {
            if model.showPlan, let plan=model.plan {
                planDetails(plan)
            } else if model.archive {
                ScrollView {
                    if model.recentNotes.isEmpty {Text("Здесь появятся сохранённые заметки.").foregroundStyle(muted).padding()}
                    ForEach(Array(model.recentNotes.enumerated()),id:\.offset) { _,note in
                        Text(note).font(.system(size:13)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                        Divider()
                    }
                }
                HStack {
                    Button("Назад"){model.archive=false;editing=true}
                    Spacer()
                    Button("Папка заметок"){model.revealNotes()}
                }.buttonStyle(ActionStyle())
            } else {
                ZStack(alignment:.topLeading) {
                    if model.draft.isEmpty {
                        Text("Запишите мысль или начните с @Умник…")
                            .foregroundStyle(muted).padding(.horizontal,6).padding(.top,1)
                    }
                    TextEditor(text:$model.draft).scrollContentBackground(.hidden).focused($editing)
                        .accessibilityLabel("Мысль для Lumo")
                }.font(.system(size:15)).padding(11)
                 .background(Color.black.opacity(0.32),in:RoundedRectangle(cornerRadius:18))
                 .modifier(LiveGlass(radius:18,tint:Color.black.opacity(0.18)))
                 .overlay(RoundedRectangle(cornerRadius:18).strokeBorder(mint.opacity(editing ? 0.35 : 0),lineWidth:1).allowsHitTesting(false))
                if let plan=model.plan {
                    Button { model.showPlan=true } label: {
                        HStack(spacing:7) {
                            Image(systemName:plan.checks.issue ? "exclamationmark.circle" : "person.2")
                            Text(plan.format).fontWeight(.medium).lineLimit(1)
                            Spacer(minLength:4)
                            Text(plan.checks.label).lineLimit(1).layoutPriority(1)
                            Image(systemName:"chevron.right")
                        }.font(.system(size:12)).foregroundStyle(plan.checks.issue ? Color.orange : violet)
                            .contentShape(Rectangle())
                    }.help("Кто возьмёт задачу, какие файлы получатся и что нужно для старта")
                } else if codex {
                    Text("Поручение будет передано Codex через ChatGPT.").font(.caption).foregroundStyle(violet)
                }
                HStack {
                    Button {model.loadNotes();model.archive=true} label:{Label("Заметки",systemImage:"folder")}
                    Spacer()
                    if !model.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty {
                        Button("Допишу в офисе"){model.enter("draft")}
                            .disabled(model.sending)
                            .help("Перенести текст в поле новой мысли. Команда пока не начнёт работу.")
                    }
                    Button("Сохранить"){model.saveNote()}.help("Записать на Mac без запуска")
                        .disabled(model.draft.isEmpty || model.sending)
                    Button {model.send()} label:{Label(model.sending ? "Отправляю…" : (model.plan?.checks.codex == true && model.plan?.checks.confirm == false ? "В Codex" : "Поручить"),systemImage:"arrow.up")}
                        .buttonStyle(ActionStyle(primary:true)).keyboardShortcut(.return,modifiers:.command)
                        .disabled(model.sending || model.pulse==nil || model.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                        .help("Передать команде · ⌘ ↩")
                }.buttonStyle(ActionStyle())
            }
        }
    }
    private func planDetails(_ plan:DraftPlan) -> some View {
        VStack(alignment:.leading,spacing:9) {
            HStack {
                Button {model.showPlan=false; editing=true} label:{Label("К мысли",systemImage:"chevron.left")}
                    .foregroundStyle(mint)
                Spacer()
                Text(plan.format).bold().lineLimit(1)
            }
            ScrollView {
                VStack(alignment:.leading,spacing:6) {
                    let c=plan.checks
                    Text(c.label).foregroundColor(c.issue ? .orange : mint)
                    if c.codex {
                        Button("Написать код на Mac") {model.chooseMac();editing=true}
                            .buttonStyle(ActionStyle()).help("Изменить черновик без отправки в Codex")
                    }
                    if !c.question.isEmpty { Text(c.question) }
                    if !c.files.isEmpty { Text(c.files.joined(separator:"   ·   ")).bold() }
                    if c.permission != c.label && !c.files.isEmpty { Text(c.permission) }
                    if !c.tools.isEmpty { Text("Доступны на Mac · "+c.tools.joined(separator:", ")).foregroundStyle(muted) }
                    ForEach(c.notes,id:\.self) { Text($0).foregroundStyle(muted) }
                    Divider()
                    ForEach(plan.people,id:\.role) { person in
                        Text(person.new ? "+ "+person.role : person.name+" · "+person.role).foregroundStyle(violet)
                        if let focus=person.focus, !focus.isEmpty { Text(focus) }
                    }
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,8)
            }
        }.font(.system(size:13)).padding(12).modifier(LiveGlass(radius:17))
    }
    private var agents:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:10) {
                if let p=model.pulse {
                    HStack {
                        Text(p.state).foregroundColor(mint).bold()
                        if running {Text(Date(timeIntervalSince1970:p.stamp),style:.timer).monospacedDigit()}
                        Spacer()
                        if p.queued>0 {Button("В очереди · \(p.queued) ↗"){model.enter("queue")}.foregroundStyle(violet)}
                        Button("Ответить · \(p.attention)  ↗"){model.enter("queue")}.disabled(p.attention==0)
                    }
                    Text(p.task.isEmpty ? "Выберите сотрудника в офисе или напишите @имя." : p.task).lineLimit(2)
                    ForEach(p.links,id:\.seat) { link in
                        Button {model.viewDesk(link)} label: {
                            HStack(spacing:10) {
                                Image(systemName:link.question.isEmpty ? "macwindow" : "bubble.left.fill")
                                    .foregroundStyle(link.question.isEmpty ? mint : violet)
                                VStack(alignment:.leading,spacing:2) {
                                    Text(link.name+" · "+link.role).fontWeight(.semibold).lineLimit(1)
                                    Text(link.question.isEmpty ? link.status : link.question)
                                        .foregroundStyle(muted).lineLimit(2).multilineTextAlignment(.leading)
                                }
                                Spacer()
                                Image(systemName:"arrow.up.right").foregroundStyle(muted)
                            }.padding(10).modifier(LiveGlass(radius:15,control:true))
                        }.help("Открыть окно сотрудника")
                    }
                    if running && p.total>0 {ProgressView(value:Double(min(p.done,p.total)),total:Double(p.total)).tint(mint)}
                    if p.state=="Пауза" {Text(p.releasing ? "Останавливаю инструменты…" : "Перед продолжением проверю задачу и исходные файлы.").foregroundStyle(muted)}
                }
                Divider()
                ForEach(["Codex","Claude Code","OpenCode"],id:\.self) { agent in
                    let key=agent == "Claude Code" ? "claude" : agent.lowercased()
                    HStack {
                        Text(agent).bold()
                        Text(model.external[key] ?? "Ответы и доступ").foregroundStyle(muted).font(.caption)
                        Spacer()
                        Button(agent=="Codex" ? "В ChatGPT  ↗" : "В Терминал  ↗") {
                            model.openApp(agent=="Codex" ? "com.openai.codex" : "com.apple.Terminal")
                        }.foregroundStyle(mint)
                    }
                }
            }.font(.system(size:13)).padding(.horizontal,3)
        }
    }
    private var music:some View {
        VStack(spacing:15) {
            HStack {
                Picker("Плеер",selection:$model.player) {Text("Spotify").tag("Spotify");Text("Музыка").tag("Music")}
                    .labelsHidden().pickerStyle(.segmented).frame(width:200)
                    .onChange(of:model.player){_,_ in model.song=""; model.message=""}
                Spacer()
                Button("Открыть плеер  ↗"){model.openApp(model.musicID)}.foregroundStyle(mint)
            }
            HStack {
                Image(systemName:"waveform").foregroundStyle(violet).font(.title2)
                if model.song.isEmpty { Button("Что играет?"){model.control("read")} }
                else { Text(model.song).lineLimit(1) }
            }.frame(maxWidth:.infinity,minHeight:49).modifier(LiveGlass(radius:19,tint:violet.opacity(0.10)))
            HStack(spacing:32) {
                Button {model.control("previous track")} label:{Image(systemName:"backward.fill")}.help("Предыдущий")
                Button {model.control("playpause")} label:{Image(systemName:"playpause.fill").foregroundStyle(mint)}.help("Пуск или пауза")
                Button {model.control("next track")} label:{Image(systemName:"forward.fill")}.help("Следующий")
            }.font(.title2).padding(.vertical,9).padding(.horizontal,23)
             .modifier(LiveGlass(radius:23))
        }
    }
    private var recap:some View {
        VStack(alignment:.leading,spacing:10) {
            if let p=model.pulse {
                HStack {Text("Запуски").bold();Spacer();Text("Сегодня   \(p.today)").foregroundStyle(mint);Text("7 дней   \(p.week)").foregroundStyle(violet)}
                    .padding(.vertical,9).padding(.horizontal,14).modifier(LiveGlass(radius:18))
                ScrollView {
                    ForEach(Array(p.recent.enumerated()),id:\.offset) { _,row in
                        HStack { Text(row.task).lineLimit(1);Spacer();Text(row.state).foregroundStyle(muted).fixedSize() }.padding(.vertical,4)
                    }
                }
            }
        }.font(.system(size:13))
    }
    private var shelf:some View {
        VStack(spacing:8) {
            HStack {
                Text("Перетащите файл сюда или на чёлку").foregroundStyle(muted)
                Spacer()
                Button("Добавить…"){
                    let picker=NSOpenPanel()
                    picker.allowsMultipleSelection=true;picker.canChooseDirectories=true
                    picker.beginSheetModal(for:model.panel){ response in
                        if response == .OK {picker.urls.forEach{model.addFile($0)}}
                    }
                }.foregroundStyle(mint)
            }
            Toggle("Новые снимки с рабочего стола до выхода из Live",isOn:$model.collectScreens)
                .toggleStyle(.switch).controlSize(.small).foregroundColor(muted)
                .frame(maxWidth:.infinity,alignment:.leading)
                .onChange(of:model.collectScreens) {_,enabled in model.watchScreenshots(enabled)}
            if model.files.isEmpty {
                VStack(spacing:8) {
                    Image(systemName:"tray.and.arrow.down").font(.title).foregroundStyle(mint)
                    Text("На полке хранятся ссылки. Файлы останутся на месте.").foregroundStyle(muted)
                }.frame(maxWidth:.infinity,maxHeight:.infinity).modifier(LiveGlass(radius:18))
            } else {
                ScrollView {
                    ForEach(model.files,id:\.self) { file in
                        HStack {
                            Image(nsImage:NSWorkspace.shared.icon(forFile:file.path)).resizable().frame(width:22,height:22)
                            Text(file.lastPathComponent).lineLimit(1).truncationMode(.middle).help(file.path)
                            Spacer()
                            Button("Показать"){NSWorkspace.shared.activateFileViewerSelecting([file])}.foregroundStyle(mint)
                            Button {model.remove(file)} label:{Image(systemName:"xmark").padding(5)}.help("Снять с полки")
                        }.padding(.horizontal,10).padding(.vertical,6).modifier(LiveGlass(radius:15)).onDrag{NSItemProvider(object:file as NSURL)}
                    }
                }
            }
        }.font(.system(size:13))
    }
}
