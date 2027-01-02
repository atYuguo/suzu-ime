import Foundation

/// 平台一侧的 HTTP 与地址规则。只连 127.0.0.1
extension OfflineChecks {
    static func addresses() throws {
        typealias A = RemoteAddress
        func normal(_ s: String) -> String? { A.normalize(s)?.absoluteString }
        for (typed, want) in [("dav.example.com", "https://dav.example.com/"), (" HTTPS://Dav.Example.com/dav ", "https://dav.example.com/dav/"),
                              ("nas:5006/a b", "https://nas:5006/a%20b/"), ("https://dav.example.com:443/", "https://dav.example.com/"),
                              ("192.168.1.2:5244/dav", "https://192.168.1.2:5244/dav/"), ("[fd00::1]:80", "https://[fd00::1]:80/")] {
            try check(normal(typed) == want, "地址补全：\(typed) → \(normal(typed) ?? "nil")")
        }
        for bad in ["", "http://127.0.0.1/", "http://192.168.1.2/dav", "https://", "ftp://example.com/", "https://alice:secret@example.com/", "https://example.com/?a=1", "https://example.com/a/../b",
                    "https://example.com/a%2fb/", "https://exa mple.com/", "192,168,1,2", "a,b.com", "192.168.1", "192.168.1.300", "1234", "nas..local", "-a.com"] {
            try check(normal(bad) == nil, "不接受的地址：\(bad)")
        }
        for (typed, want) in [("192，168,1。2", "1921681.2"), ("192。168。1。28：18080／dav", "192.168.1.28:18080/dav"), (" https://nas.local /a,b c", "https://nas.local/a,b c"),
                              ("https:/", "https:/"), ("[fd00::1]", "[fd00::1]")] {
            try check(A.clean(typed) == want, "去掉多余的字符：\(typed) → \(A.clean(typed))")
        }
        for (typed, server, port) in [("http://192.168.1.28:18080/dav/", "http://192.168.1.28/dav/", "18080"), ("192.168.1.28:18080", "192.168.1.28", "18080"),
                                      ("https://dav.example.com/dav/", "https://dav.example.com/dav/", ""), ("[fd00::1]:81/x", "[fd00::1]/x", "81")] {
            try check(A.split(typed) == (server, port) && A.join(server, port: port) == typed, "拆分和合并端口：\(typed)")
        }
        try check(A.join("nas.local:81", port: "82") == "nas.local:81" && A.check("", port: "80") == .empty && A.check("192,168,1,28", port: "80") == .server, "两栏的检查")
        try check(["0", "65536", "8a"].allSatisfy { A.check("nas.local", port: $0) == .port } && ["", "1", "65535"].allSatisfy { A.check("nas.local", port: $0) == nil }, "端口范围")
        let base = A.normalize("https://dav.example.com/我的/")!, root = A.root(base)
        try check(root.absoluteString == "https://dav.example.com/%E6%88%91%E7%9A%84/Suzu/" && A.root(root) == root, "同步目录只加一层")
        try check(A.url(root: root, path: ["a b#?%.bin"], directory: false)?.absoluteString == root.absoluteString + "a%20b%23%3F%25.bin", "逐段编码")
        try check(A.url(root: root, path: [], directory: true) == root, "目录请求带末尾的斜杠")
        for path in [[".."], ["."], [""], ["a/b"], ["ok", ".."]] { try check(A.url(root: root, path: path, directory: false) == nil, "越出根目录的路径：\(path)") }

        for (u, inside) in [("https://dav.example.com/%e6%88%91%E7%9A%84/Suzu/x", true), ("https://dav.example.com:443/我的/Suzu", true),
                            ("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu2/x", false), ("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu/%2e%2e/x", false),
                            ("https://dav.example.com/%E6%88%91%E7%9A%84/Suzu/..%2fx", false), ("http://dav.example.com/%E6%88%91%E7%9A%84/Suzu/x", false),
                            ("https://dav.example.com:8443/%E6%88%91%E7%9A%84/Suzu/x", false), ("https://example.com/%E6%88%91%E7%9A%84/Suzu/x", false)] {
            try check(A.isInside(URL(string: u)!, root: root) == inside, "是否在根目录内：\(u)")
        }

        for (typed, needed) in [("dav.example.com", true), ("https://dav.example.com:5244", true), ("192.168.1.2:5244/dav", false), ("https://dav.example.com/dav/", false),
                                ("dav.example.com/dav", false), ("http://192.168.1.2/dav", false)] {
            try check(RemoteFinder.needed(typed) == needed, "要不要找地址：\(typed)")
        }
    }

    static func http() throws {
        let server = TestServer { _ in .status(200) }
        let root = server.url("/dav/Suzu/"), login = "Basic " + Data("alice:p@ss 密码".utf8).base64EncodedString()
        var options = RemoteHTTP.Options()
        options.idleTimeout = 1
        options.fileLimit = 100_000
        options.listLimit = 1000
        func make(_ root: URL, options o: RemoteHTTP.Options? = nil) -> RemoteHTTP {
            RemoteHTTP(root: root, account: "alice", password: "p@ss 密码", options: o ?? options)
        }
        let http = make(root)
        func reset(_ answer: @escaping @Sendable (TestServer.Request) -> TestServer.Reply) {
            server.forget()
            server.respond(answer)
        }

        for method in ["PROPFIND", "GET", "PUT", "MKCOL", "DELETE"] {
            NetworkAccess.testPolicy.withLock { $0 = NetworkAccess(internet: true, bluetooth: true) }
            try check(http.send(.init(method: method)).error == "cancelled" && server.requests.isEmpty, "其他权限不能代替 WebDAV")
        }
        NetworkAccess.testPolicy.withLock { $0 = NetworkAccess(webDAV: true) }
        try check(make(URL(string: "http://fixture.invalid/")!).send(.init(method: "GET")).error == "untrusted", "拒绝明文")
        try check(http.send(.init(method: "POST")).error == "untrusted" && server.requests.isEmpty, "拒绝额外 HTTP 方法")
        // 请求照原样发出，账号只由这里加
        let bytes = Data((0...255).map { UInt8($0) }) + Data("\r\n\0".utf8)
        reset { .init(status: 200, headers: ["Set-Cookie": "sid=1; Path=/", "ETag": "\"v1\""], body: $0.body) }
        var r = http.send(.init(method: "PUT", path: ["a b.bin"], headers: [("Depth", "1"), ("Authorization", "Bearer x"), ("Cookie", "c=1")], body: bytes))
        _ = http.send(.init(method: "MKCOL", directory: true))
        let seen = server.requests
        try check(r.status == 200 && r.body == bytes && r.header("etag") == "\"v1\"", "二进制内容原样收发")
        try check(seen.count == 2 && seen[0].method == "PUT" && seen[0].target == "/dav/Suzu/a%20b.bin" && seen[0].body == bytes && seen[0].headers["depth"] == "1", "请求行、请求头和正文")
        try check(seen.allSatisfy { $0.headers["authorization"] == login && $0.headers["cookie"] == nil }, "登录信息由平台加，不存也不发 Cookie")
        try check(seen[1].method == "MKCOL" && seen[1].target == "/dav/Suzu/", "目录请求的网址")
        try check(URLCredentialStorage.shared.allCredentials.keys.allSatisfy { $0.host != "127.0.0.1" }, "登录信息不进系统的凭据存储")

        // 401 只问一次
        for header in [["WWW-Authenticate": "Basic realm=\"x\""], ["WWW-Authenticate": "Digest realm=\"x\", nonce=\"y\""], [:]] {
            reset { _ in .status(401, header) }
            r = http.send(.init(method: "PROPFIND", directory: true))
            try check(r.status == 401 && server.requests.count == 1, "401 不重试：\(header)，\(server.requests.count) 次")
        }
        reset { _ in .status(429, ["Retry-After": "120"]) }
        r = http.send(.init(method: "GET", path: ["a"]))
        try check(r.status == 429 && r.header("retry-after") == "120" && server.requests.count == 1, "429 带回等待时间，不重试")

        let other = TestServer { _ in .status(200) }
        for status in [301, 302, 303, 307, 308] {
            for method in ["GET", "PUT", "PROPFIND"] {
                for dest in ["/dav/Suzu/b", other.url("/outside").absoluteString, "http://fixture.invalid/"] {
                    reset { _ in .status(status, ["Location": dest]) }
                    r = http.send(.init(method: method, path: ["a"]))
                    try check(r.error == "untrusted" && server.requests.count == 1 && other.requests.isEmpty, "拒绝 \(status) 跳转")
                }
            }
        }

        // 大小、断开、超时、取消
        for noLength in [false, true] {
            reset { _ in .init(status: 200, body: Data(count: 100_001), noLength: noLength) }
            r = http.send(.init(method: "GET", path: ["a"]))
            try check(r.status == 0 && r.error == "other" && r.body.isEmpty, "超过大小上限，长度\(noLength ? "未知" : "已知")")
        }
        reset { _ in .init(status: 200, body: Data(count: 100_000)) }
        try check(http.send(.init(method: "GET", path: ["a"])).body.count == 100_000, "正好到上限")
        reset { _ in .init(status: 207, body: Data(count: 1001)) }
        try check(http.send(.init(method: "PROPFIND", directory: true)).error == "other", "列表的上限更小")
        reset { _ in .init(status: 200, body: Data(count: 10), length: 1000) }
        r = http.send(.init(method: "GET", path: ["a"]))
        try check(r.status == 0 && r.error == "network" && r.body.isEmpty, "传到一半断开不能当成功")
        reset { _ in .init(hangUp: true) }
        try check(http.send(.init(method: "PUT", path: ["a"], body: Data("x".utf8))).error == "network", "没有答话就断开")
        reset { _ in .init(stall: true) }
        var start = Date()
        try check(http.send(.init(method: "GET", path: ["a"])).error == "network" && Date().timeIntervalSince(start) < 5, "没有动静就超时")
        var patient = options
        patient.idleTimeout = 30
        let slow = make(root, options: patient)
        reset { _ in .init(stall: true) }
        start = Date()
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.3) { slow.cancel() }
        try check(slow.send(.init(method: "GET", path: ["a"])).error == "cancelled" && Date().timeIntervalSince(start) < 5, "取消正在发的请求")
        server.forget()
        try check(slow.send(.init(method: "GET", path: ["a"])).error == "cancelled" && server.requests.isEmpty, "取消后不再发请求")

        reset { _ in .init(stall: true) }
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.2) {
            NetworkAccess.testPolicy.withLock { $0.webDAV = false }
        }
        try check(http.send(.init(method: "GET", path: ["a"])).error == "cancelled", "关闭 WebDAV 时中止当前请求")
        NetworkAccess.testPolicy.withLock { $0 = NetworkAccess(webDAV: true) }
    }

    static func certificates(in dir: URL) throws {
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let script = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("tls_server.py")
        let p = Process(), out = Pipe()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = ["-I", script.path, dir.path]
        p.standardOutput = out
        try p.run()
        defer { p.terminate() }
        let line = String(decoding: out.fileHandleForReading.availableData, as: UTF8.self)
        guard let port = Int(line.trimmingCharacters(in: .whitespacesAndNewlines)) else { throw Failure(detail: "HTTPS 测试服务没有启动") }
        let r = RemoteHTTP(root: URL(string: "https://127.0.0.1:\(port)/")!, account: "a", password: "b").send(.init(method: "GET", path: ["a"]))
        try check(r.status == 0 && r.error == "untrusted", "自签证书不可信：\(r.error)")
        p.terminate()
        try check(out.fileHandleForReading.readDataToEndOfFile().isEmpty, "证书不可信时请求没有发出去")
    }

    static func finder() throws {
        let server = TestServer { $0.target == "/dav/" ? .status(401) : .init(status: 200, body: Data("<html>".utf8)) }
        let host = "fixture.invalid:\(server.port)"
        try check(RemoteFinder.find("https://" + host) == .address(URL(string: "https://\(host)/dav/")!), "找到常见的 /dav/")
        try check(server.requests.allSatisfy { $0.headers["authorization"] == nil && $0.method == "PROPFIND" }, "找地址时不带账号")
        server.respond { _ in .status(404) }
        try check(RemoteFinder.find("https://" + host) == .failed("bad_address"), "能连上但没有 WebDAV")
        server.respond { $0.target == "/dav/" ? .status(207) : .status(405) }
        try check(RemoteFinder.find(host, options: .init(idleTimeout: 1)) == .address(URL(string: "https://\(host)/dav/")!), "没写协议时只尝试 HTTPS")
    }
}
