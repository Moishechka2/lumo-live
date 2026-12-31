import AppKit
import SwiftUI
import WebKit

/// The panel and the pinned windows only speak to this build's loopback service.
enum OfficeHTTP {
    struct Refused: Error { let message: String }
    private final class LocalOnly: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }
    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.httpShouldSetCookies = false
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        return URLSession(configuration: config, delegate: LocalOnly(), delegateQueue: nil)
    }()

    static func data(_ request: URLRequest) async throws -> Data {
        guard let url = request.url, url.host == "127.0.0.1", url.scheme == "http",
              url.user == nil, url.password == nil else { throw URLError(.badURL) }
        let (bytes, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse, http.url == url else {
            throw URLError(.badServerResponse)
        }
        guard http.statusCode == 200 else {
            if let reply = try? JSONDecoder().decode([String:String].self, from: bytes),
               let message = reply["error"] {
                throw Refused(message: String(message.prefix(220)))
            }
            throw URLError(.badServerResponse)
        }
        return bytes
    }

    static func command(_ url: URL, _ fields: [String:String]) async throws {
        var req = URLRequest(url: url.appendingPathComponent("command"), timeoutInterval: 12)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue(String(url.absoluteString.dropLast()), forHTTPHeaderField: "Origin")
        req.httpBody = try JSONEncoder().encode(fields)
        let bytes = try await data(req)
        let reply = try JSONDecoder().decode([String:String].self, from: bytes)
        guard let id = reply["id"], !id.isEmpty,
              fields["id"] == nil || fields["id"] == id else {
            throw URLError(.badServerResponse)
        }
    }

    static func explain(_ error: Error) -> String {
        (error as? Refused)?.message ?? "Связь с офисом прервалась. Проверьте статус перед повтором."
    }
}

struct DeskStatus: Decodable, Equatable {
    struct Step: Decodable, Equatable { let time: Double; let line: String }
    struct Question: Decodable, Equatable { let token, text: String }
    struct Frame: Decodable, Equatable { let image, label: String; let click: [Double]? }
    let id, role, name, task, state, control, status, engine, assignment, text: String
    let slot: Int
    let current, releasing, active: Bool
    let events: [Step]
    let question: Question?
    let frames: [Frame]
    var seat: Seat { Seat(id: id, slot: slot, role: role) }
    var finished: Bool {
        !current && !["Вопрос", "Подтверждение", "В очереди", "Работа", "Пауза"].contains(state)
    }
}

extension Live: WKScriptMessageHandler {
    func registerDeskBridge() {
        view.configuration.userContentController.add(self, name:"lumoDesk")
        view.configuration.userContentController.add(self, name:"lumoSteps")
        view.configuration.userContentController.add(self, name:"lumoDeskReturn")
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        guard message.webView === view, view.url == url, !terminating,
              message.frameInfo.isMainFrame, message.frameInfo.request.url == url else {return}
        if message.name == "lumoDeskReturn" {
            guard let run=message.body as? String, deskFollow.displayed.keys.contains(where:{$0.id==run}) else {return}
            leaveDesks(for:window)
            return
        }
        if message.name == "lumoSteps" {
            guard let raw=message.body as? [[String:Any]],raw.count<=8,
                  let data=try? JSONSerialization.data(withJSONObject:raw),
                  let steps=try? JSONDecoder().decode([DeskStep].self,from:data),
                  steps.allSatisfy({$0.valid}), Set(steps.map{$0.id}).count<=1 else {return}
            #if !ISLAND_CHECK
            followSteps(steps)
            #endif
            return
        }
        guard message.name == "lumoDesk",
              let data = message.body as? [String:Any],
              let id = data["id"] as? String, id.count == 32,
              id.range(of: "^[a-f0-9]{32}$", options:.regularExpression) != nil,
              let role = data["role"] as? String, !role.isEmpty, role.count < 150,
              let slot = data["slot"] as? Int, (0...128).contains(slot) else { return }
        let seat = Seat(id:id, slot:slot, role:role)
        pin(seat)
    }

    func pin(_ seat: Seat) {
        deskFollow.detach(seat)
        if let desk = desks[seat] {
            if desk.window.isMiniaturized {desk.window.deminiaturize(nil)}
            desk.window.makeKeyAndOrderFront(nil)
            return
        }
        let desk = DeskWindow(self, seat:seat)
        desks[seat] = desk
        desk.show()
    }

    func followSteps(_ steps:[DeskStep]) {
        let allowed = NSApp.isActive && window.isKeyWindow && window.isVisible &&
            window.occlusionState.contains(.visible) && window.attachedSheet == nil &&
            !window.isMiniaturized && !island.panel.isVisible && NSApp.modalWindow == nil
        let manual=Set(desks.keys).subtracting(deskFollow.displayed.keys)
        let changes=deskFollow.update(steps,allowed:allowed,pinned:manual)
        for seat in changes.close { desks[seat]?.close() }
        for seat in changes.open where desks[seat] == nil {
            let desk=DeskWindow(self,seat:seat)
            desks[seat]=desk
            desk.show(automatic:true)
        }
    }

    func leaveDesks(for target:NSWindow?) {
        guard !terminating, !deskFollow.displayed.isEmpty else {return}
        if let target,desks.values.contains(where:{$0.window === target}) {return}
        let visible=NSApp.orderedWindows.filter { $0.isVisible && !$0.isMiniaturized }
        let foremost=visible.lazy.compactMap { candidate in
            self.deskFollow.displayed.keys.first { self.desks[$0]?.window === candidate }
        }.first
        for seat in deskFollow.leave(front:foremost) {
            desks[seat]?.close()
        }
    }
}

@MainActor
final class DeskWindow: NSObject, NSWindowDelegate, ObservableObject {
    let window: NSWindow
    let seat: Seat
    private weak var app: Live?
    private var observing: Task<Void,Never>?
    private var version = 0
    private var loadedFrame = ""
    private var drafts: [String:String] = [:]
    @Published var snapshot: DeskStatus?
    @Published var offline = ""
    @Published var notice = ""
    @Published var answer = ""
    @Published var sending = false
    @Published var photo: NSImage?
    @Published var showingFrame = ""
    @Published var askToStop = false

    init(_ app: Live, seat: Seat) {
        self.app = app
        self.seat = seat
        window = NSWindow(contentRect:NSRect(x:0,y:0,width:470,height:564),
                          styleMask:[.titled,.resizable,.closable,.miniaturizable,.fullSizeContentView],
                          backing:.buffered,defer:false)
        super.init()
        window.delegate = self
        window.minSize = NSSize(width:372,height:395)
        window.title = seat.role + " · Lumo Live"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.isReleasedWhenClosed = false
        window.isMovableByWindowBackground = true
        window.tabbingMode = .disallowed
        window.appearance = NSAppearance(named:.darkAqua)
        window.contentView = NSHostingView(rootView:DeskView(desk:self))
        window.center()
        if let screen = app.window.screen?.visibleFrame {
            let count = app.desks.count
            let offset = CGFloat(count / 2 % 6) * 24
            let x = count % 2 == 0 ? screen.maxX - window.frame.width - 22 - offset : screen.minX + 22 + offset
            window.setFrameTopLeftPoint(NSPoint(x:max(screen.minX,x),y:screen.maxY-48-offset))
        }
    }

    func show(automatic:Bool=false) {
        if automatic { window.orderFront(nil) }
        else { window.makeKeyAndOrderFront(nil) }
        observing = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, self.app != nil else {return}
                if self.window.isVisible && !self.window.isMiniaturized && !self.sending {
                    await self.refresh()
                }
                if self.snapshot?.finished == true && self.offline.isEmpty {return}
                let live = self.snapshot?.state == "Работа" && self.offline.isEmpty
                try? await Task.sleep(nanoseconds:live ? 650_000_000 : 2_500_000_000)
            }
        }
    }
    func close() { window.close() }
    func windowShouldClose(_ sender:NSWindow) -> Bool {
        if app?.desks[seat] === self { app?.deskFollow.dismiss(seat) }
        return true
    }
    func windowWillMiniaturize(_ notification:Notification) {
        if app?.desks[seat] === self { app?.deskFollow.dismiss(seat) }
    }
    func windowDidBecomeKey(_ notification:Notification) {
        // Reading or interacting pins the window. Never auto-close an answer draft.
        if app?.desks[seat] === self { app?.deskFollow.detach(seat) }
    }
    func windowWillClose(_ notification: Notification) {
        version += 1
        observing?.cancel()
        window.contentView = nil
        guard app?.desks[seat] === self else {return}
        app?.deskFollow.detach(seat)
        app?.desks.removeValue(forKey:seat)
    }
    func enterOffice() { app?.enterOffice("office",fromKeyboard:false) }

    func refresh() async {
        guard let app, app.desks[seat] === self else {return}
        version += 1
        let tick = version
        let path = "workstation/\(seat.id)/\(seat.slot)"
        let url = app.url.appendingPathComponent(path).appending(queryItems:[URLQueryItem(name:"role",value:seat.role)])
        do {
            let data = try await OfficeHTTP.data(URLRequest(url:url,timeoutInterval:4))
            guard !Task.isCancelled, tick == version else {return}
            let status = try JSONDecoder().decode(DeskStatus.self,from:data)
            guard status.seat == seat else {throw OfficeHTTP.Refused(message:"Окно относится к другой задаче.")}
            if snapshot?.control != status.control || snapshot?.state != status.state {askToStop=false}
            if status != snapshot {
                if snapshot?.question?.token != status.question?.token {
                    if let before=snapshot?.question, !answer.isEmpty {
                        drafts[before.token]=answer
                    }
                    answer=status.question.flatMap {drafts[$0.token]} ?? ""
                }
                snapshot = status
                window.title = status.name + " · " + seat.role + " · Lumo Live"
            }
            if !offline.isEmpty {offline=""}
            if !status.frames.contains(where:{$0.image == showingFrame}) {showingFrame=""}
            await imageForCurrentFrame()
        } catch {
            if tick == version {offline=OfficeHTTP.explain(error)}
        }
    }

    var frame: DeskStatus.Frame? {
        snapshot?.frames.first(where: {$0.image == showingFrame}) ?? snapshot?.frames.last
    }
    func imageForCurrentFrame() async {
        guard let f=frame, f.image != loadedFrame || photo==nil, let url=app?.url,
              f.image.range(of:"^\(seat.id)-view-[0-9]{1,24}[.]jpg$",options:.regularExpression) != nil else {return}
        photo=nil
        let request=URLRequest(url:url.appendingPathComponent("result/"+f.image),timeoutInterval:4)
        guard let bytes=try? await OfficeHTTP.data(request), f.image == frame?.image,
              let image=NSImage(data:bytes) else {loadedFrame="";return}
        loadedFrame=f.image
        photo=image
    }

    func send(_ action:String, _ observed:DeskStatus) {
        guard let app, app.desks[seat] === self, window.isVisible, !sending, offline.isEmpty,
              let current=snapshot, current.seat == observed.seat, current.control == observed.control,
              current.state == observed.state, !current.releasing else {return}
        var fields = ["action":action,"id":seat.id,"slot":String(seat.slot),"role":seat.role,"control":current.control]
        if action=="reply_desk" {
            guard let q=current.question, q.token == observed.question?.token,
                  !answer.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else {return}
            fields["note"]=answer
            fields["question"]=q.token
        } else {
            guard current.current, ["resume","pause","stop"].contains(action) else {return}
        }
        version += 1
        sending=true; notice=""; askToStop=false
        Task {
            defer {sending=false}
            do {
                try await OfficeHTTP.command(app.url,fields)
                if action=="reply_desk" {
                    if let key=current.question?.token {drafts.removeValue(forKey:key)}
                    answer="";notice="Ответ передан"
                }
                app.island.refresh(force:true)
            } catch {notice=OfficeHTTP.explain(error)}
            await refresh()
        }
    }
}

struct DeskView: View {
    @ObservedObject var desk: DeskWindow
    private let accent = Color(red:0.54,green:0.92,blue:0.78)
    private let quiet = Color(red:0.67,green:0.72,blue:0.80)
    private let ink = Color(red:0.89,green:0.92,blue:0.97)
    private let violet = Color(red:0.76,green:0.69,blue:1)
    private var symbol: String {
        switch desk.seat.role {
        case "Браузер": return "safari"
        case "Картограф": return "map"
        case "Финансовый аналитик": return "chart.bar.xaxis"
        case "Программист": return "chevron.left.forwardslash.chevron.right"
        case "Дизайнер": return "paintbrush"
        case "Проверяющий": return "checklist"
        case "Координатор": return "point.3.connected.trianglepath.dotted"
        default: return "person.crop.circle"
        }
    }

    var body: some View {
        VStack(spacing:0) {
            HStack(spacing:9) {
                Spacer()
                Text("Lumo Live").fontWeight(.semibold)
                Text(String(desk.seat.id.prefix(8))).monospaced()
            }.font(.system(size:11)).foregroundStyle(quiet).padding(.horizontal,18).frame(height:30)
            if let p=desk.snapshot {
                header(p)
                Divider()
                if !desk.offline.isEmpty {warning(desk.offline)}
                ScrollView {
                    VStack(alignment:.leading,spacing:15) {
                        if let q=p.question {question(p,q)}
                        VStack(alignment:.leading,spacing:6) {
                            Text(p.assignment.isEmpty ? "Задача" : "Поручение").foregroundStyle(quiet).font(.caption)
                            Text(p.assignment.isEmpty ? p.task : p.assignment).font(.system(size:14,weight:.medium))
                                .lineSpacing(3).textSelection(.enabled).fixedSize(horizontal:false,vertical:true)
                            if !p.assignment.isEmpty && p.task != p.assignment {
                                DisclosureGroup("Вся задача") {Text(p.task).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)}
                                    .font(.system(size:12)).foregroundStyle(quiet)
                            }
                        }
                        if let frame=desk.frame {browser(frame,p)}
                        if !p.text.isEmpty && p.text != p.assignment && p.text != p.question?.text {
                            VStack(alignment:.leading,spacing:8) {
                                Text(p.active ? "Сейчас в работе" : p.status=="Приостановлено" ? "Незавершённый фрагмент" : "Материал сотрудника")
                                    .font(.caption).foregroundStyle(violet)
                                Text(p.text).font(.system(size:14)).lineSpacing(4).textSelection(.enabled)
                                    .fixedSize(horizontal:false,vertical:true).frame(maxWidth:.infinity,alignment:.leading)
                            }.padding(14).modifier(LiveGlass(radius:17))
                        }
                        if !p.events.isEmpty {
                            VStack(alignment:.leading,spacing:9) {
                                Text("Последние действия").font(.caption).foregroundStyle(quiet)
                                ForEach(p.events.indices.reversed(),id:\.self) { i in
                                    let step=p.events[i]
                                    HStack(alignment:.firstTextBaseline,spacing:9) {
                                        Text(Date(timeIntervalSince1970:step.time),style:.time).monospacedDigit().foregroundStyle(quiet)
                                        Text(step.line).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                                    }.font(.system(size:12))
                                }
                            }
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading).padding(20)
                }
                if !desk.notice.isEmpty {warning(desk.notice)}
                Divider()
                controls(p)
            } else if !desk.offline.isEmpty {
                Spacer()
                warning(desk.offline)
                Button("В офис",action:desk.enterOffice)
                Spacer()
            } else { Spacer(); ProgressView("Открываю рабочее место…"); Spacer() }
        }
        .frame(maxWidth:.infinity,maxHeight:.infinity)
        .foregroundStyle(ink)
        .background(LiveBackdrop().ignoresSafeArea())
        .tint(accent).preferredColorScheme(.dark)
    }

    private func header(_ p:DeskStatus) -> some View {
        HStack(spacing:12) {
            Image(systemName:symbol).font(.system(size:21)).foregroundStyle(accent)
                .frame(width:44,height:44).modifier(LiveGlass(radius:16,tint:accent.opacity(0.13)))
            VStack(alignment:.leading,spacing:3) {
                Text(p.name).font(.system(size:19,weight:.bold,design:.rounded))
                Text(p.role).font(.system(size:12)).foregroundStyle(quiet)
            }.lineLimit(1)
            Spacer(minLength:4)
            VStack(alignment:.trailing,spacing:4) {
                Text(p.releasing ? "Освобождаю Mac…" : p.current && p.state=="Пауза" ? "Пауза" : p.active ? p.status : p.finished ? p.state : p.status)
                    .font(.system(size:12,weight:.semibold)).foregroundStyle(p.active ? accent : violet)
                if !p.engine.isEmpty { Text(p.engine).font(.system(size:11)).foregroundStyle(quiet) }
            }.lineLimit(2).multilineTextAlignment(.trailing)
        }.padding(.horizontal,20).padding(.top,5).padding(.bottom,16)
    }
    private func warning(_ text:String) -> some View {
        Text(text).font(.system(size:12)).foregroundStyle(text=="Ответ передан" ? accent : .orange)
            .frame(maxWidth:.infinity,alignment:.leading).padding(.horizontal,18).padding(.vertical,8)
    }
    private func question(_ p:DeskStatus,_ q:DeskStatus.Question) -> some View {
        VStack(alignment:.leading,spacing:10) {
            Text("Нужен ваш ответ").font(.caption).foregroundStyle(accent)
            Text(q.text).font(.system(size:15,weight:.medium)).fixedSize(horizontal:false,vertical:true)
            TextField("Ответ для сотрудника",text:$desk.answer,axis:.vertical).lineLimit(2...5)
                .textFieldStyle(.plain).padding(10).disabled(desk.sending)
                .background(.black.opacity(0.24),in:RoundedRectangle(cornerRadius:12))
                .overlay(RoundedRectangle(cornerRadius:12).strokeBorder(.white.opacity(0.2)).allowsHitTesting(false))
            HStack {
                Spacer()
                Button("Ответить") {desk.send("reply_desk",p)}.buttonStyle(ActionStyle(primary:true))
                    .keyboardShortcut(.return,modifiers:.command)
                    .disabled(desk.sending || !desk.offline.isEmpty || desk.answer.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
        }.padding(14).modifier(LiveGlass(radius:17,tint:accent.opacity(0.08)))
    }

    private func browser(_ frame:DeskStatus.Frame,_ p:DeskStatus) -> some View {
        VStack(alignment:.leading,spacing:8) {
            if let photo=desk.photo {
                Image(nsImage:photo).resizable().aspectRatio(contentMode:.fit)
                    .overlay { GeometryReader { geo in
                        if let xy=frame.click, xy.count==2, xy.allSatisfy({ (0.0...1.0).contains($0) }) {
                            Circle().strokeBorder(.mint,lineWidth:3).shadow(radius:2).frame(width:21,height:21)
                                .position(x:geo.size.width*xy[0],y:geo.size.height*xy[1])
                        }
                    }}.clipShape(RoundedRectangle(cornerRadius:9)).frame(maxWidth:.infinity,maxHeight:295)
                    .accessibilityLabel(frame.label)
            } else { Text("Кадр пока недоступен").foregroundStyle(quiet) }
            HStack {
                Text(frame.label).font(.caption).foregroundStyle(quiet)
                Spacer()
                ForEach(p.frames.indices,id:\.self) { i in
                    let item=p.frames[i]
                    Button(String(i+1)) {
                        desk.showingFrame=item.image
                        Task {await desk.imageForCurrentFrame()}
                    }.buttonStyle(ActionStyle(primary:frame==item)).disabled(frame==item).help(item.label)
                }
            }
        }
    }
    private func controls(_ p:DeskStatus) -> some View {
        HStack(spacing:12) {
            if desk.askToStop && p.current {
                Text("Остановить задачу?").fontWeight(.medium)
                Spacer()
                Button("Назад") {desk.askToStop=false}
                Button("Остановить",role:.destructive) {desk.send("stop",p)}
            } else {
                Button("В офис ↗",action:desk.enterOffice)
                Spacer()
                if p.current {
                    Button("Стоп") {desk.askToStop=true}.foregroundStyle(.orange)
                    let paused=p.state=="Пауза"
                    Button {desk.send(paused ? "resume" : "pause",p)} label: {
                        Label(paused ? "Продолжить" : "Пауза офиса",systemImage:paused ? "play.fill" : "pause.fill")
                    }.disabled(p.releasing)
                } else if p.question != nil {
                    Text("⌘ ↩   Ответить").foregroundStyle(quiet)
                } else { Text(p.finished ? "Из истории проекта" : p.state).foregroundStyle(quiet) }
            }
        }.controlSize(.large).font(.system(size:12,weight:.medium)).buttonStyle(ActionStyle())
            .disabled(desk.sending || !desk.offline.isEmpty || p.releasing)
            .padding(.horizontal,20).padding(.vertical,12)
    }
}

