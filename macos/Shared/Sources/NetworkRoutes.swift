import Foundation

// MARK: - 应用级站点与 CDN 线路探测及路由

/// Suzu 外部资源涉及的五个站点/镜像节点
enum RouteEndpoint: String, CaseIterable, Codable, Identifiable, Sendable {
    case github
    case cloudflare
    case edgeone
    case huggingface
    case hfMirror

    var id: String { rawValue }

    var displayName: String {
        switch self {
        case .github: return "GitHub"
        case .cloudflare: return String(localized: "Cloudflare 镜像")
        case .edgeone: return String(localized: "EdgeOne 镜像")
        case .huggingface: return "Hugging Face"
        case .hfMirror: return "HF-Mirror"
        }
    }

    var host: String {
        switch self {
        case .github: return "github.com"
        case .cloudflare: return "download.suzu-ime.com"
        case .edgeone: return "mirror.suzu-ime.com"
        case .huggingface: return "huggingface.co"
        case .hfMirror: return "hf-mirror.com"
        }
    }

    // models.json 中 PG200 和 PG100 共用的词表。只用于手动 HEAD 探测。
    static let probeSHA256 = "16a9b481d23159418c6455d76f36569a9d97d6ce1d5303f5431ce0c621e4fc7c"

    /// 轻量探测地址（HEAD，不拉正文，不消耗 GitHub API 限额）
    var probeURL: URL {
        switch self {
        case .cloudflare, .edgeone:
            // 只查固定文件的响应头，不访问原版的更新清单或画廊。
            return URL(string: "https://\(host)/blob/\(Self.probeSHA256)")!
        default:
            return URL(string: "https://\(host)/")!
        }
    }
}

/// 备用镜像的尝试顺序，不影响原站、应用更新与词库名录。
enum ResourceRoutePreference: String, CaseIterable, Codable, Identifiable, Sendable {
    case auto
    case cloudflare
    case edgeone

    var id: String { rawValue }

    var title: String {
        switch self {
        case .auto: return String(localized: "自动")
        case .cloudflare: return String(localized: "Cloudflare 镜像")
        case .edgeone: return String(localized: "EdgeOne 镜像")
        }
    }
}

/// 模型下载线路偏好（通用模型、Pleroma 模型）
enum ModelRoutePreference: String, CaseIterable, Codable, Identifiable, Sendable {
    case auto
    case huggingface
    case hfMirror

    var id: String { rawValue }

    var title: String {
        switch self {
        case .auto: return String(localized: "自动")
        case .huggingface: return "Hugging Face"
        case .hfMirror: return "HF-Mirror"
        }
    }
}

enum RouteProbeStatus: Equatable, Sendable {
    case unknown
    case probing
    case reachable(latencyMs: Int)
    case unreachable

    var isReachable: Bool {
        if case .reachable = self { return true }
        return false
    }
}

struct NetworkRouteConfig: Codable, Equatable, Sendable {
    var resourceRoute: ResourceRoutePreference = .auto
    var modelRoute: ModelRoutePreference = .auto

    static let fileName = "network_routes.hardened.json"

    static func load(from userDataDir: URL) -> NetworkRouteConfig {
        let url = userDataDir.appendingPathComponent(fileName)
        guard let data = try? Data(contentsOf: url),
              let decoded = try? JSONDecoder().decode(NetworkRouteConfig.self, from: data) else {
            return NetworkRouteConfig()
        }
        return decoded
    }

    func save(to userDataDir: URL) {
        try? FileManager.default.createDirectory(at: userDataDir, withIntermediateDirectories: true)
        let url = userDataDir.appendingPathComponent(Self.fileName)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        try? encoder.encode(self).write(to: url, options: .atomic)
    }
}

struct NetworkRouteSnapshot: Equatable, Sendable {
    var config: NetworkRouteConfig = NetworkRouteConfig()
    var statuses: [RouteEndpoint: RouteProbeStatus] = Dictionary(
        uniqueKeysWithValues: RouteEndpoint.allCases.map { ($0, .unknown) }
    )
    var lastProbedAt: Date?
    var isProbing: Bool = false

    func status(of endpoint: RouteEndpoint) -> RouteProbeStatus {
        statuses[endpoint] ?? .unknown
    }

    /// 两个 Suzu 镜像节点（Cloudflare / EdgeOne）的先后顺序。
    /// 手动偏好优先；否则按探测连通性与延迟排序（默认 Cloudflare 在前）。
    func orderedMirrorEndpoints() -> [RouteEndpoint] {
        switch config.resourceRoute {
        case .edgeone: return [.edgeone, .cloudflare]
        case .cloudflare: return [.cloudflare, .edgeone]
        case .auto: break
        }
        let cf = status(of: .cloudflare)
        let eo = status(of: .edgeone)
        switch (cf, eo) {
        case (.unreachable, .reachable):
            return [.edgeone, .cloudflare]
        case (.reachable(let cfMs), .reachable(let eoMs)) where eoMs + 40 < cfMs:
            return [.edgeone, .cloudflare]
        default:
            return [.cloudflare, .edgeone]
        }
    }

    /// 模型原站排在两条备用镜像之前。手动选定时不再额外下载数据测速。
    var modelOrigins: [URL] {
        let useMirror = config.modelRoute == .hfMirror ||
            (config.modelRoute == .auto && status(of: .huggingface) == .unreachable && status(of: .hfMirror).isReachable)
        let endpoints: [RouteEndpoint] = useMirror ? [.hfMirror, .huggingface] : [.huggingface, .hfMirror]
        return endpoints.map { URL(string: "https://\($0.host)")! }
    }
}

/// 应用级网络线路状态中心（线程安全，供下载模块和设置界面共用）
final class NetworkRoutes: @unchecked Sendable {
    static let shared = NetworkRoutes()
    static let changedNotification = Notification.Name("Suzu.networkRoutesChanged")

    private let lock = NSLock()
    private var _snapshot = NetworkRouteSnapshot()
    private var userDataDir: URL?
    private var probeTask: Task<Void, Never>?

    var snapshot: NetworkRouteSnapshot {
        lock.withLock { _snapshot }
    }

    /// 绑定用户数据目录并载入已保存的线路偏好，不发起探测
    func bind(userDataDir: URL) {
        let loaded = NetworkRouteConfig.load(from: userDataDir)
        lock.withLock {
            self.userDataDir = userDataDir
            _snapshot.config = loaded
        }
        postChanged()
    }

    func setResourceRoute(_ pref: ResourceRoutePreference) {
        let dir: URL?
        let cfg: NetworkRouteConfig
        (dir, cfg) = lock.withLock {
            _snapshot.config.resourceRoute = pref
            return (userDataDir, _snapshot.config)
        }
        if let dir { cfg.save(to: dir) }
        postChanged()
    }

    func setModelRoute(_ pref: ModelRoutePreference) {
        let dir: URL?
        let cfg: NetworkRouteConfig
        (dir, cfg) = lock.withLock {
            _snapshot.config.modelRoute = pref
            return (userDataDir, _snapshot.config)
        }
        if let dir { cfg.save(to: dir) }
        postChanged()
    }

    /// 强制重新并发探测全部 5 个站点；每完成一个节点立即广播更新
    func probeAll(timeout: TimeInterval = 3.5) async {
        guard HardenedAccess.internet else { return }
        let task: Task<Void, Never> = lock.withLock {
            if let existing = probeTask { return existing }
            _snapshot.isProbing = true
            for endpoint in RouteEndpoint.allCases {
                _snapshot.statuses[endpoint] = .probing
            }
            let created = Task.detached(priority: .utility) { [weak self] in
                guard let self else { return }
                await self.runProbes(timeout: timeout)
            }
            probeTask = created
            return created
        }
        postChanged()
        await task.value
    }

    private func runProbes(timeout: TimeInterval) async {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = timeout
        config.waitsForConnectivity = false
        let delegate = HardenedAccess.NoRedirect()
        let session = URLSession(configuration: config, delegate: delegate, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }

        await withTaskGroup(of: (RouteEndpoint, RouteProbeStatus).self) { group in
            for endpoint in RouteEndpoint.allCases {
                group.addTask {
                    let result = await Self.probe(endpoint, session: session, timeout: timeout)
                    return (endpoint, result)
                }
            }
            for await (endpoint, status) in group {
                lock.withLock {
                    _snapshot.statuses[endpoint] = status
                }
                postChanged()
            }
        }

        lock.withLock {
            _snapshot.isProbing = false
            _snapshot.lastProbedAt = Date()
            probeTask = nil
        }
        postChanged()
    }

    private static func probe(_ endpoint: RouteEndpoint, session: URLSession, timeout: TimeInterval) async -> RouteProbeStatus {
        var req = URLRequest(url: endpoint.probeURL)
        req.httpMethod = "HEAD"
        req.cachePolicy = .reloadIgnoringLocalCacheData
        req.timeoutInterval = timeout
        req.setValue("Suzu", forHTTPHeaderField: "User-Agent")
        let start = CFAbsoluteTimeGetCurrent()
        do {
            try HardenedAccess.requireInternet()
            let (_, response) = try await session.data(for: req)
            guard let http = response as? HTTPURLResponse, (200..<400).contains(http.statusCode) else {
                return .unreachable
            }
            let ms = max(1, Int(((CFAbsoluteTimeGetCurrent() - start) * 1000).rounded()))
            return .reachable(latencyMs: ms)
        } catch {
            return .unreachable
        }
    }

    private func postChanged() {
        NotificationCenter.default.post(name: Self.changedNotification, object: nil)
    }
}
