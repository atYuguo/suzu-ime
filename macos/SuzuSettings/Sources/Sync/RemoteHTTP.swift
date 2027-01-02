import Foundation

/// 搬运用的 HTTP（ime-303）。适配器只给出方法和路径，网址、账号和跳转都由这里处理，规则见 remote/store.h。
/// 不写缓存和 Cookie，不自动重试，也不记日志。send 会阻塞，在后台线程调用，一次只发一个请求。
final class RemoteHTTP: @unchecked Sendable {
    struct Request {
        var method: String
        var path: [String] = []
        var directory = false
        var headers: [(String, String)] = []
        var body = Data()
    }

    struct Response {
        var status = 0
        var error = ""                       // remote::Error 的代号，收到响应时为空
        var headers: [(String, String)] = []
        var body = Data()

        func header(_ name: String) -> String? { headers.first { $0.0.caseInsensitiveCompare(name) == .orderedSame }?.1 }
    }

    struct Options: Sendable {
        var idleTimeout: TimeInterval = 30   // 多久没有收发就算断开
        var totalTimeout: TimeInterval = 600
        var fileLimit = 64 << 20
        var listLimit = 8 << 20
        var proxy: [String: any Sendable]?            // 为 nil 时用系统的代理设置。只用于测试
    }

    private let root: URL
    private let login: String?
    private let options: Options
    private let relay = Relay()
    private let session: URLSession
    private let lock = NSLock()
    private var stopped = false
    private var running: URLSessionTask?

    /// Only the native remote adapter supplies paths and payloads. Discovery uses no credentials.
    init(root: URL, account: String?, password: String = "", options: Options = Options()) {
        self.root = root
        self.options = options
        login = account.map { "Basic " + Data("\($0):\(password)".utf8).base64EncodedString() }
        let c = URLSessionConfiguration.ephemeral
        #if SUZU_OFFLINE_CHECKS
        c.protocolClasses = [TestServer.Fixture.self] + (c.protocolClasses ?? [])
        #endif
        c.urlCache = nil
        c.httpCookieStorage = nil
        c.httpCookieAcceptPolicy = .never
        c.httpShouldSetCookies = false
        c.urlCredentialStorage = nil
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.timeoutIntervalForRequest = options.idleTimeout
        c.timeoutIntervalForResource = options.totalTimeout
        c.waitsForConnectivity = false
        c.httpAdditionalHeaders = ["User-Agent": "Suzu"]
        if let proxy = options.proxy { c.connectionProxyDictionary = proxy }
        session = URLSession(configuration: c, delegate: relay, delegateQueue: nil)
    }

    deinit { session.invalidateAndCancel() }

    var isCancelled: Bool { lock.withLock { stopped } }

    /// 正在发的请求立刻结束，之后的也不再发
    func cancel() {
        let task = lock.withLock { stopped = true; return running }
        task?.cancel()
    }

    func send(_ r: Request) -> Response {
        guard NetworkAccess.current.webDAV else { return Response(error: "cancelled") }
        guard root.scheme == "https", RemoteAddress.normalize(root.absoluteString) != nil,
              let url = RemoteAddress.url(root: root, path: r.path, directory: r.directory),
              RemoteAddress.isInside(url, root: root),
              ["PROPFIND", "GET", "PUT", "MKCOL", "DELETE"].contains(r.method),
              login != nil || r.method == "PROPFIND",
              r.body.isEmpty || r.method == "PROPFIND" || r.method == "PUT"
        else { return Response(error: "untrusted") }
        var q = URLRequest(url: url)
        q.httpMethod = r.method
        q.httpShouldHandleCookies = false
        for (k, v) in r.headers where !["authorization", "cookie", "host"].contains(k.lowercased()) { q.setValue(v, forHTTPHeaderField: k) }
        if let login { q.setValue(login, forHTTPHeaderField: "Authorization") }
        if !r.body.isEmpty || r.method == "PUT" { q.httpBody = r.body }

        let job = Exchange(limit: r.method == "GET" ? options.fileLimit : options.listLimit)
        let task = session.dataTask(with: q)
        relay.add(task, job)                 // 先登记，马上被取消时也收得到结束通知
        let go = lock.withLock {
            if !stopped { running = task }
            return !stopped
        }
        let watch = NetworkWatch(allowed: { NetworkAccess.current.webDAV }, cancel: { task.cancel() })
        defer { withExtendedLifetime(watch) {} }
        if go && NetworkAccess.current.webDAV { task.resume() } else { task.cancel() }
        job.done.wait()
        lock.withLock { running = nil }
        guard NetworkAccess.current.webDAV, !isCancelled else { return Response(error: "cancelled") }
        guard !(300..<400).contains(job.response.status) else { return Response(error: "untrusted") }
        return job.response
    }

    // MARK: - 收发

    /// 一次请求。只在会话的代理队列上读写，done 之后才由发请求的线程读
    private final class Exchange: @unchecked Sendable {
        let limit: Int
        let done = DispatchSemaphore(value: 0)
        var response = Response()
        var tooLarge = false
        var refused = false                  // 服务器不认登录信息，response 是它的答复

        init(limit: Int) {
            self.limit = limit
        }

        func take(_ http: HTTPURLResponse?) {
            response.status = http?.statusCode ?? 401
            response.headers = http?.allHeaderFields.compactMap { k, v in (k as? String).map { ($0, "\(v)") } } ?? []
        }
    }

    private final class Relay: NSObject, URLSessionDataDelegate, @unchecked Sendable {
        private let lock = NSLock()
        private var jobs: [ObjectIdentifier: Exchange] = [:]

        func add(_ task: URLSessionTask, _ job: Exchange) { lock.withLock { jobs[ObjectIdentifier(task)] = job } }

        private func job(_ task: URLSessionTask) -> Exchange? { lock.withLock { jobs[ObjectIdentifier(task)] } }

        // 不跟随任何重定向，避免暴露登录信息、同步路径和请求正文。
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
            completionHandler(nil)
        }

        // 证书按系统是否信任处理。登录信息已经带上，服务器再要就是不对：记下它的答复就结束，
        // 用其他处置方式系统会把请求再发一次，有的服务器会因此锁定更久
        func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                        completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
            let way = challenge.protectionSpace.authenticationMethod
            if way == NSURLAuthenticationMethodServerTrust || way == NSURLAuthenticationMethodClientCertificate || challenge.protectionSpace.isProxy() {
                return completionHandler(.performDefaultHandling, nil)
            }
            if let job = job(task) {
                job.refused = true
                job.take(challenge.failureResponse as? HTTPURLResponse)
            }
            completionHandler(.cancelAuthenticationChallenge, nil)
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                        completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void) {
            guard let job = job(dataTask), let http = response as? HTTPURLResponse else { return completionHandler(.cancel) }
            job.take(http)
            job.tooLarge = http.expectedContentLength > Int64(job.limit)
            completionHandler(job.tooLarge ? .cancel : .allow)
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
            guard let job = job(dataTask), !job.tooLarge else { return }
            if job.response.body.count + data.count > job.limit {
                job.tooLarge = true
                dataTask.cancel()
            } else {
                job.response.body.append(data)
            }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
            guard let job = lock.withLock({ jobs.removeValue(forKey: ObjectIdentifier(task)) }) else { return }
            if job.tooLarge {
                job.response = Response(error: "other")
            } else if let error, !job.refused {
                job.response = Response(error: Self.name(error))
            }
            job.done.signal()
        }

        private static func name(_ error: any Error) -> String {
            switch (error as? URLError)?.code {
            case .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateHasUnknownRoot, .serverCertificateNotYetValid,
                 .clientCertificateRejected, .clientCertificateRequired, .appTransportSecurityRequiresSecureConnection: "untrusted"
            case .cancelled: "cancelled"
            default: "network"
            }
        }
    }
}

// MARK: - 找地址

/// 用户只写了主机时，不带账号试几个常见的位置
enum RemoteFinder {
    enum Found: Equatable {
        case address(URL)
        case failed(String)                  // remote::Error 的代号
    }

    static func needed(_ text: String) -> Bool {
        RemoteAddress.normalize(text).map(RemoteAddress.isBare) ?? false
    }

    /// 要试好几个，所以每个只等一小会儿
    static func find(_ text: String, options: RemoteHTTP.Options = .init(idleTimeout: 8)) -> Found {
        guard NetworkAccess.current.webDAV else { return .failed("cancelled") }
        guard let base = RemoteAddress.normalize(text) else { return .failed("bad_address") }
        let http = RemoteHTTP(root: base, account: nil, options: options)
        for path in RemoteAddress.isBare(base) ? [[], ["dav"], ["webdav"], ["remote.php", "webdav"]] : [[]] {
            let r = http.send(.init(method: "PROPFIND", path: path, directory: true, headers: [("Depth", "0")]))
            if r.status == 0 { return .failed(r.error) }
            if r.status == 207 || r.status == 401, let found = RemoteAddress.url(root: base, path: path, directory: true) { return .address(found) }
        }
        return .failed("bad_address")
    }
}
