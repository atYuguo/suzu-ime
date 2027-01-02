import Foundation

import os

/// HTTPS requests to this reserved domain stay entirely in memory. No HTTP exception,
/// certificate override or DNS lookup is needed to exercise the real sync adapter.
final class TestServer: @unchecked Sendable {
    struct Request {
        var method = "", target = ""
        var headers: [String: String] = [:]   // 名称都转成小写
        var body = Data()
    }

    struct Reply {
        var status = 200
        var headers: [String: String] = [:]
        var body = Data()
        var length: Int?                      // 声明的长度与实际不同，用来扮演中途断开
        var noLength = false                  // 不说长度，靠断开表示结束
        var stall = false                     // 不答话也不断开
        var hangUp = false                    // 直接断开

        static func status(_ s: Int, _ headers: [String: String] = [:]) -> Reply { Reply(status: s, headers: headers) }
    }

    private static let servers = OSAllocatedUnfairLock(initialState: [Int: TestServer]())
    let port: Int
    private let lock = NSLock()
    private var seen: [Request] = []
    private var answer: @Sendable (Request) -> Reply

    init(_ answer: @escaping @Sendable (Request) -> Reply) {
        self.answer = answer
        port = Self.servers.withLock { 12000 + $0.count }
        Self.servers.withLock { $0[port] = self }
    }

    final class Fixture: URLProtocol, @unchecked Sendable {
        override class func canInit(with request: URLRequest) -> Bool { request.url?.host == "fixture.invalid" }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        private let stopped = OSAllocatedUnfairLock(initialState: false)
        override func stopLoading() { stopped.withLock { $0 = true } }

        override func startLoading() {
            guard let url = request.url, url.scheme == "https", let port = url.port,
                  let server = TestServer.servers.withLock({ $0[port] }) else {
                client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
                return
            }
            var input = Request(method: request.httpMethod ?? "", target: url.path(percentEncoded: true))
            for (k,v) in request.allHTTPHeaderFields ?? [:] { input.headers[k.lowercased()] = v }
            if let body = request.httpBody { input.body = body }
            else if let stream = request.httpBodyStream {
                stream.open()
                defer { stream.close() }
                var bytes = [UInt8](repeating: 0, count: 4096)
                while true {
                    let count = stream.read(&bytes, maxLength: bytes.count)
                    if count <= 0 { break }
                    input.body.append(contentsOf: bytes.prefix(count))
                }
            }
            let reply = server.lock.withLock { server.seen.append(input); return server.answer }(input)
            if reply.stall {
                DispatchQueue.global().asyncAfter(deadline: .now() + request.timeoutInterval) { [self] in
                    if !stopped.withLock({ $0 }) { client?.urlProtocol(self, didFailWithError: URLError(.timedOut)) }
                }
                return
            }
            guard !reply.hangUp && (reply.length == nil || reply.length == reply.body.count) else {
                client?.urlProtocol(self, didFailWithError: URLError(.networkConnectionLost))
                return
            }
            var headers = reply.headers
            if !reply.noLength { headers["Content-Length"] = String(reply.body.count) }
            let response = HTTPURLResponse(url: url, statusCode: reply.status, httpVersion: "HTTP/1.1", headerFields: headers)!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: reply.body)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    var requests: [Request] { lock.withLock { seen } }
    func forget() { lock.withLock { seen = [] } }
    func respond(_ answer: @escaping @Sendable (Request) -> Reply) { lock.withLock { self.answer = answer } }
    func url(_ path: String) -> URL { URL(string: "https://fixture.invalid:\(port)\(path)")! }
}

/// 内存里的 WebDAV 目录，要登录。上级目录不存在时 PUT 返回 409
final class DavFolder: @unchecked Sendable {
    private let lock = NSLock()
    private var dirs: Set<String> = ["/dav/"]
    private var stored: [String: (data: Data, version: Int)] = [:]
    private var version = 0
    private let login: String

    init(account: String, password: String) { login = "Basic " + Data("\(account):\(password)".utf8).base64EncodedString() }

    /// 文件名，不含目录
    var names: [String] { lock.withLock { stored.keys.map { ($0 as NSString).lastPathComponent }.sorted() } }
    var contents: [Data] { lock.withLock { stored.values.map(\.data) } }

    func answer(_ r: TestServer.Request) -> TestServer.Reply {
        guard r.headers["authorization"] == login else { return .status(401, ["WWW-Authenticate": "Basic realm=\"test\""]) }
        guard let path = r.target.removingPercentEncoding else { return .status(400) }
        return lock.withLock { act(r, path) }
    }

    private func act(_ r: TestServer.Request, _ path: String) -> TestServer.Reply {
        let parent = String(path[...path.dropLast().lastIndex(of: "/")!])
        switch r.method {
        case "MKCOL":
            guard !dirs.contains(path) else { return .status(405) }
            guard dirs.contains(parent) else { return .status(409) }
            dirs.insert(path)
            return .status(201)
        case "PROPFIND":
            guard dirs.contains(path) else { return .status(404) }
            func item(_ href: String, _ props: String) -> String {
                "<D:response><D:href>\(href.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed)!)</D:href><D:propstat><D:prop>\(props)</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
            }
            var x = "<?xml version=\"1.0\"?><D:multistatus xmlns:D=\"DAV:\">" + item(path, "<D:resourcetype><D:collection/></D:resourcetype>")
            for (name, f) in stored where name.hasPrefix(path) { x += item(name, "<D:resourcetype/><D:getetag>\"\(f.version)\"</D:getetag>") }
            return .init(status: 207, headers: ["Content-Type": "application/xml"], body: Data((x + "</D:multistatus>").utf8))
        case "PUT":
            guard dirs.contains(parent) else { return .status(409) }
            version += 1
            stored[path] = (r.body, version)
            return .status(201)
        case "GET":
            return stored[path].map { .init(status: 200, body: $0.data) } ?? .status(404)
        case "DELETE":
            return .status(stored.removeValue(forKey: path) == nil ? 404 : 204)
        default:
            return .status(405)
        }
    }
}
