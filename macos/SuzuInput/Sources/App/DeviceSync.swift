import AppKit
import Foundation
import os

private let syncLog = Logger(subsystem: "izumiii.suzu.inputmethod", category: "sync")

extension SuzuApp {
    // 菜单手动同步，完成或失败由核心事件通知。
    static func requestSync() {
        guard let core else { return }
        switch core.syncUserData() {
        case SUZU_OK:
            active?.showNotice("正在同步用户数据…", duration: 1.5)
        case SUZU_E_NOT_READY:
            active?.showNotice("正在部署或同步，请稍后再试", duration: 1.5)
        default:
            active?.showNotice("同步失败", duration: 1.8)
        }
    }
}

/// 设备同步（ime-201）：输入法进程持有输入核心，同步服务跑在这里；设置 App 经控制通道读状态、发操作。
///
/// - 设备之间经蓝牙直连（[SyncBluetooth]），不需要共同的网络，也不监听端口。
/// - 设置 App 打开同步页才启动：页面每秒来读一次状态，停止来读或明说离开后就断开。
/// - 只有本机明确允许才启用蓝牙，不继承上游发现偏好、原局域网开关或配对记录。
/// - 换核心（CoreSwap）前先 [stop]，装好新核心后再 [attach]。
final class DeviceSync: @unchecked Sendable {
    static let shared = DeviceSync()

    struct Nearby {
        let id: String
        let name: String
        let platform: String
    }

    // 句柄必须与创建它的核心一起跨队列传递。停用时先在生命周期锁下断开蓝牙队列，
    // 之后只有后台销毁任务能再访问该句柄。
    struct Service: @unchecked Sendable {
        let core: CoreHandle
        let raw: OpaquePointer
    }

    /// 同步页多久没来读状态就当它已关掉。App 在后台时定时器会变慢，留出余量
    private static let pageTimeout: Duration = .seconds(15)

    // 控制请求使用核心裸指针，不能与停用、热替换核心交错。回调只拿 lock。
    private let lifecycle = NSLock()
    private let lock = NSLock()
    private let bluetooth = SyncBluetooth()
    private var service: Service?
    private var myId = ""
    private var myName = ""

    private var pageTimer: DispatchSourceTimer?
    private var pageSeen = ContinuousClock.now
    private var pendingCore: CoreHandle?                  // 已装好、还没启动服务的核心
    private var nearby: [String: Nearby] = [:]           // 蓝牙已接上的设备，按设备 id
    private var prompt: [String: Any]?
    private var busy: [String: String] = [:]
    private var pairing = false
    private var noticeSeq = 0
    private var notices: [[String: Any]] = []             // 最近的结果提示，设置页按 seq 去重

    private var nearbyOn: Bool { HardenedAccess.bluetoothSync }
    private var pageActive: Bool { nearbyOn && lock.withLock { pageTimer != nil } }

    /// 同步页开着：接通蓝牙，并从现在起重新计时
    private func pageOpen() {
        guard nearbyOn else { pageClosed(); return }
        lock.lock()
        defer { lock.unlock() }
        guard let service else { return }
        pageSeen = .now
        guard pageTimer == nil else { return }
        bluetooth.start(service)
        let t = DispatchSource.makeTimerSource(queue: .global(qos: .utility))
        t.schedule(deadline: .now() + 5, repeating: 5)
        t.setEventHandler { [weak self] in self?.checkPage() }
        t.resume()
        pageTimer = t
    }

    private func checkPage() {
        lifecycle.lock()
        defer { lifecycle.unlock() }
        lock.lock()
        // 连续时钟包含睡眠时间，调整系统日期不会延长蓝牙发现窗口。
        let gone = pageTimer != nil && pageSeen.duration(to: .now) >= Self.pageTimeout
        lock.unlock()
        if gone || !nearbyOn { pageClosed() }
    }

    private func pageClosed() {
        lock.lock()
        guard let timer = pageTimer else { lock.unlock(); return }
        timer.cancel()
        nearby.removeAll()
        prompt = nil
        pairing = false
        busy.removeAll()
        pageTimer = nil
        lock.unlock()
        bluetooth.stop()
    }

    // MARK: - 生命周期

    /// 核心装好后调用。服务等同步页来要时才启动
    func attach(core: CoreHandle, userDataDir: URL) {
        lifecycle.lock()
        defer { lifecycle.unlock() }
        lock.lock()
        pendingCore = core
        lock.unlock()
    }

    private func start(core: CoreHandle) {
        lock.lock()
        defer { lock.unlock() }
        guard service == nil else { return }
        let api = core.library.api
        guard let create = api.pointee.suzu_sync_create else {
            syncLog.info("core has no device sync")
            return
        }
        let name = Host.current().localizedName ?? "Mac"
        var out: OpaquePointer?
        let ctx = Unmanaged.passUnretained(self).toOpaque()
        let st = name.withCString { n in
            "macos".withCString { p in
                create(core.raw, n, p, { user, event, detail in
                    guard let user, let event, let detail else { return }
                    Unmanaged<DeviceSync>.fromOpaque(user).takeUnretainedValue()
                        .onEvent(String(cString: event), String(cString: detail))
                }, ctx, &out)
            }
        }
        guard st == SUZU_OK, let out else {
            syncLog.error("sync create failed \(st.rawValue)")
            return
        }
        service = Service(core: core, raw: out)
        pendingCore = nil
        myName = name
        myId = (Self.object(Self.takeString(api, { api.pointee.suzu_sync_identity_json?(out, $0) ?? SUZU_E_NOT_IMPLEMENTED }))?["id"] as? String) ?? ""
    }

    /// 停掉服务并放下核心引用。销毁要等进行中的会话结束，放到后台做，完成后才放下旧核心。
    func stop(completion: @escaping @Sendable () -> Void = {}) {
        lifecycle.lock()
        lock.lock()
        let stopped = service
        service = nil
        pendingCore = nil
        nearby.removeAll()
        prompt = nil
        busy = [:]
        pairing = false
        lock.unlock()
        pageClosed()
        bluetooth.detach()
        lifecycle.unlock()
        guard let stopped else { completion(); return }
        DispatchQueue.global(qos: .utility).async {
            stopped.core.library.api.pointee.suzu_sync_destroy?(stopped.raw)
            withExtendedLifetime(stopped) {}
            completion()
        }
    }

    // MARK: - 事件（核心的工作线程）

    private func onEvent(_ event: String, _ detail: String) {
        let o = Self.object(detail) ?? [:]
        let peer = o["peer"] as? String ?? ""
        lock.lock()
        // 断开的回调可能晚于关闭页面。不要把已清空的设备和配对码重新放回状态。
        guard service != nil, pageTimer != nil || (event != "link" && event != "pair_code" && event != "sync_progress")
        else { lock.unlock(); return }
        switch event {
        case "link":
            nearby[peer] = o["up"] as? Bool ?? false
                ? Nearby(id: peer, name: o["name"] as? String ?? "", platform: o["platform"] as? String ?? "") : nil
        case "pair_code":
            prompt = o
        case "paired":
            prompt = nil
            pairing = false
        case "unpaired":
            busy[peer] = nil
        case "pair_failed":
            prompt = nil
            pairing = false
            addNotice(peer: peer, ok: false, text: o["error"] as? String ?? "", pair: true)
        case "sync_progress":
            busy[peer] = o["stage"] as? String ?? ""
        case "synced":
            busy[peer] = nil
            let ok = o["ok"] as? Bool ?? false
            let unpaired = o["unpaired"] as? Bool ?? false
            let text = (ok ? o["note"] : o["error"]) as? String ?? ""
            addNotice(peer: peer, ok: ok || unpaired, text: unpaired && text.isEmpty ? "对方已解除配对" : text, pair: false)
            if ok, let applied = o["config_applied"] as? String, applied != "[]" {
                // 收到对方的配置：重新读设置并部署，让需要部署的项生效
                DispatchQueue.main.async {
                    MainActor.assumeIsolated {
                        SuzuApp.reloadSettings()
                        SuzuApp.requestDeploy()
                    }
                }
            }
        default:
            break
        }
        lock.unlock()
    }

    private func addNotice(peer: String, ok: Bool, text: String, pair: Bool) {
        noticeSeq += 1
        notices.append(["seq": noticeSeq, "peer": peer, "ok": ok, "text": text, "pair": pair])
        if notices.count > 8 { notices.removeFirst(notices.count - 8) }
    }

    // MARK: - 控制通道（设置 App 发来的请求，在控制通道的队列上）

    func handle(_ req: UserDictControlIPC.Request) -> UserDictControlIPC.Response {
        lifecycle.lock()
        defer { lifecycle.unlock() }
        if req.action == "sync.leave" {
            pageClosed()
            return .init(status: Int32(SUZU_OK.rawValue), json: "{}")
        }
        let pending = lock.withLock { pendingCore }
        if let pending { start(core: pending) }   // 打开同步页：开始用同步功能
        lock.lock()
        let current = service
        lock.unlock()
        guard let current else {
            return .init(status: Int32(SUZU_E_NOT_READY.rawValue), json: "{\"error\":\"输入核心不支持设备同步或尚未就绪\"}")
        }
        let h = current.raw
        let api = current.core.library.api
        if req.action == "sync.state" { pageOpen() }
        let peer = req.peer ?? ""
        func done(_ ok: Bool, _ err: String = "") -> UserDictControlIPC.Response {
            ok ? .init(status: Int32(SUZU_OK.rawValue), json: state(api, h))
               : .init(status: Int32(SUZU_E_INVALID_ARGUMENT.rawValue), json: Self.json(["error": err]))
        }
        switch req.action {
        case "sync.state":
            return done(true)
        case "sync.nearby":
            guard let allow = req.accept else { return done(false, "未指定蓝牙同步权限") }
            HardenedAccess.bluetoothSync = allow
            if allow { pageOpen() } else { pageClosed() }
            return done(true)
        case "sync.pair":
            guard pageActive else { return done(false, "蓝牙同步已关闭") }
            // 先标“配对中”再发起，理由同 sync.now
            lock.lock(); pairing = true; lock.unlock()
            let ok = peer.withCString { api.pointee.suzu_sync_pair_linked?(h, $0, req.accept ?? false) } == SUZU_OK
            if !ok { lock.lock(); pairing = false; lock.unlock() }
            return done(ok, "对方不在附近，请确认两台设备都是 3.0 或更高版本，并打开了同步页面")
        case "sync.confirm":
            guard pageActive else { return done(false, "蓝牙同步已关闭") }
            let ok = peer.withCString { api.pointee.suzu_sync_confirm?(h, $0, req.accept ?? false) } == SUZU_OK
            lock.lock(); prompt = nil; lock.unlock()
            _ = ok   // 已经没有等待确认的配对（超时或对方先取消）时也算处理完
            return done(true)
        case "sync.now":
            guard pageActive else { return done(false, "蓝牙同步已关闭") }
            // 先标“同步中”再发起：连不上时 synced 事件可能在调用返回前就到了，后标会一直转圈
            lock.lock()
            let near = nearby[peer] != nil
            if near { busy[peer] = "connect" }
            lock.unlock()
            let ok = near && peer.withCString { api.pointee.suzu_sync_now?(h, $0) } == SUZU_OK
            if !ok { lock.lock(); busy[peer] = nil; lock.unlock() }
            return done(ok, "对方不在附近，请确认两台设备都是 3.0 或更高版本，并打开了同步页面")
        case "sync.set_peer":
            let ok = peer.withCString { p in (req.prefs ?? "{}").withCString { api.pointee.suzu_sync_set_peer?(h, p, $0) } } == SUZU_OK
            return done(ok, "设置没有保存")
        case "sync.forget":
            let ok = peer.withCString { api.pointee.suzu_sync_forget?(h, $0) } == SUZU_OK
            return done(ok, "取消配对失败")
        default:
            return .init(status: Int32(SUZU_E_NOT_FOUND.rawValue), json: "{\"error\":\"未知的控制动作\"}")
        }
    }

    private func state(_ api: UnsafePointer<SuzuCoreApi>, _ h: OpaquePointer) -> String {
        let peersRaw = Self.takeString(api) { api.pointee.suzu_sync_peers_json?(h, $0) ?? SUZU_E_NOT_IMPLEMENTED } ?? "[]"
        let peers = (try? JSONSerialization.jsonObject(with: Data(peersRaw.utf8))) as? [[String: Any]] ?? []
        lock.lock()
        defer { lock.unlock() }
        let near = nearby.values.map { ["id": $0.id, "name": $0.name, "platform": $0.platform] }
        var o: [String: Any] = [
            "id": myId, "name": myName, "peers": peers, "nearby": near,
            "busy": Array(busy.keys), "progress": busy, "pairing": pairing,
            "nearby_on": nearbyOn, "radio": bluetooth.radio.rawValue, "notices": notices,
        ]
        if let prompt { o["prompt"] = prompt }
        return Self.json(o)
    }

    // MARK: - 工具

    private static func takeString(_ api: UnsafePointer<SuzuCoreApi>,
                                   _ call: (UnsafeMutablePointer<UnsafeMutablePointer<CChar>?>) -> SuzuStatus) -> String? {
        var out: UnsafeMutablePointer<CChar>?
        guard call(&out) == SUZU_OK, let out else { return nil }
        defer { api.pointee.suzu_string_free(out) }
        return String(cString: out)
    }

    private static func object(_ s: String?) -> [String: Any]? {
        guard let s else { return nil }
        return (try? JSONSerialization.jsonObject(with: Data(s.utf8))) as? [String: Any]
    }

    private static func json(_ o: Any) -> String {
        guard let d = try? JSONSerialization.data(withJSONObject: o) else { return "{}" }
        return String(decoding: d, as: UTF8.self)
    }
}
