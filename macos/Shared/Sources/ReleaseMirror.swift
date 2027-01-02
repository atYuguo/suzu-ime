import Foundation

/// 仅供非执行资源、词库和模型使用。应用更新不经过镜像。
enum ReleaseMirror {
    static let base = URL(string: "https://download.suzu-ime.com/")!
    /// 第二个镜像：腾讯云 EdgeOne 全球加速，回源到同一个 R2，内容相同。Cloudflare 那条线不通时再试它
    static let backupHost = "mirror.suzu-ime.com"

    /// 镜像地址依次可试的线路：按应用级线路偏好与探测结果排序（Cloudflare / EdgeOne）。不是镜像的地址原样返回
    static func alternates(_ url: URL) -> [URL] {
        guard url.host == base.host || url.host == backupHost else { return [url] }
        let hosts = NetworkRoutes.shared.orderedMirrorHosts()
        let mapped = hosts.compactMap { NetworkRoutes.mirrorURL(url, host: $0) }
        return mapped.isEmpty ? [url] : mapped
    }

    /// 按应用级资源线路策略对「GitHub 直连」与「镜像」做延迟竞速：
    /// 已知 GitHub 不可用或用户手动选了镜像时，直接先打镜像，免去等待 GitHub 超时或竞速延迟。
    static func hedgedResource<T: Sendable>(
        github: @escaping @Sendable () async throws -> T,
        mirror: @escaping @Sendable () async throws -> T,
        delay: UInt64 = hedgeDelay
    ) async throws -> T {
        let attempts = NetworkRoutes.shared.snapshot.prefersMirrorForResources
            ? [mirror, github]
            : [github, mirror]
        return try await hedged(attempts, delay: delay)
    }

    /// 延迟竞速时，前一路还没结果，隔多久加发下一路（纳秒）
    static let hedgeDelay: UInt64 = 1_000_000_000

    private enum HedgeEvent<T: Sendable>: Sendable {
        case timer(Int)
        case done(Int, Result<T, Error>)
    }

    /// 延迟竞速（hedged requests），用于读名录、清单这类小请求：先发第一路（通常是 GitHub），
    /// 还没结果时每隔 delay 加发下一路，某一路失败就立刻发下一路。先拿到有效结果的那路胜出，其余取消；
    /// 都失败时抛出第一路的错误。GitHub 正常时镜像收不到请求
    static func hedged<T: Sendable>(_ attempts: [@Sendable () async throws -> T], delay: UInt64 = hedgeDelay) async throws -> T {
        precondition(!attempts.isEmpty)
        return try await withThrowingTaskGroup(of: HedgeEvent<T>.self) { group in
            var next = 0
            var pending = 0
            var errors: [Int: Error] = [:]
            func start() {
                let i = next
                let attempt = attempts[i]
                next += 1
                pending += 1
                group.addTask {
                    do {
                        return .done(i, .success(try await attempt()))
                    } catch {
                        return .done(i, .failure(error))
                    }
                }
                if next < attempts.count {
                    let armed = next
                    group.addTask {
                        try? await Task.sleep(nanoseconds: delay)
                        return .timer(armed)
                    }
                }
            }
            start()
            while pending > 0, let event = try await group.next() {
                switch event {
                case .timer(let armed):
                    // 这期间没有新发过请求才加发，失败时已经立刻发过的不重复
                    if armed == next, next < attempts.count { start() }
                case .done(_, .success(let value)):
                    group.cancelAll()
                    return value
                case .done(let i, .failure(let error)):
                    pending -= 1
                    errors[i] = error
                    if next < attempts.count { start() }
                }
            }
            group.cancelAll()
            throw errors[0] ?? errors.values.first ?? CancellationError()
        }
    }

    /// 读一个小文件（名录、清单），非 2xx 算失败
    static func fetchSmall(_ url: URL, timeout: TimeInterval = 15) async throws -> Data {
        let (data, response) = try await ReadOnlyHTTP.data(for: URLRequest(
            url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: timeout))
        if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) { throw URLError(.badServerResponse) }
        return data
    }

    /// 依次试每个地址，第一个成功的结果返回；用户取消时不再换线路
    static func firstSuccess<T>(_ urls: [URL], _ body: (URL) async throws -> T) async throws -> T {
        var last: Error = URLError(.badURL)
        for url in urls {
            do {
                return try await body(url)
            } catch {
                if isCancellation(error) || Task.isCancelled { throw error }
                last = error
            }
        }
        throw last
    }

    /// 用户取消不换线路
    static func isCancellation(_ error: Error) -> Bool {
        error is CancellationError || (error as? URLError)?.code == .cancelled
    }

    /// 词库包、模型等按 SHA-256 存放的文件（Sync Catalog Mirror 工作流上传前已核对哈希，下载方仍要自己核对）
    static func blobURL(sha256: String) -> URL { base.appendingPathComponent("blob/\(sha256.lowercased())") }

    /// 词库与模型目录的镜像（内容与仓库 main 分支上的相同）
    static func catalogURL(_ name: String) -> URL { base.appendingPathComponent("catalog/\(name)") }

    /// 按应用级资源线路顺序下载；前一路失败（连不上、非 2xx）时依次切下一路，用户取消不换线路
    static func download(from url: URL, mirror: URL) async throws -> (URL, URLResponse) {
        let urls = NetworkRoutes.shared.orderedResourceURLs(github: url, mirror: mirror)
        return try await firstSuccess(urls) { candidate in
            let (file, response) = try await ReadOnlyHTTP.download(from: candidate)
            if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
                try? FileManager.default.removeItem(at: file)
                throw URLError(.badServerResponse)
            }
            return (file, response)
        }
    }

    /// 上游提交的提交时间。GitHub API 连不上时读镜像上的 catalog/commits.json（工作流记下的词库各版本提交时间）
    static func commitDate(sha: String) async throws -> String {
        let (data, response) = try await firstSuccess(alternates(catalogURL("commits.json"))) { url in
            let (data, response) = try await ReadOnlyHTTP.data(for: URLRequest(
                url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15))
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
            return (data, response)
        }
        guard (response as? HTTPURLResponse)?.statusCode == 200, data.count < 1_048_576,
              let dates = try? JSONDecoder().decode([String: String].self, from: data),
              let date = dates[sha], date.hasSuffix("Z") else { throw URLError(.cannotParseResponse) }
        return date
    }
}
