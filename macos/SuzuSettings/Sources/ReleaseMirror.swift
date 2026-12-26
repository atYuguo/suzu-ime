import Foundation

/// 主站失败后依次试 Cloudflare 和 EdgeOne。校验值由本机或 Hardened 名录给出。
enum ReleaseMirror {
    private static var hosts: [String] {
        NetworkRoutes.shared.snapshot.orderedMirrorEndpoints().map(\.host)
    }

    static func isMirror(_ url: URL?) -> Bool {
        guard let host = url?.host else { return false }
        return hosts.contains(host)
    }

    static func blobs(_ sha256: String) -> [URL] {
        let sha = sha256.lowercased()
        guard CatalogModel.isHex(sha, count: 64) else { return [] }
        return hosts.compactMap { URL(string: "https://\($0)/blob/\(sha)") }
    }

    static func gallery(_ path: String) -> [URL] {
        guard !path.contains(".."), path.range(of: #"\A[A-Za-z0-9_][A-Za-z0-9._/-]*\z"#, options: .regularExpression) != nil
        else { return [] }
        return hosts.compactMap { URL(string: "https://\($0)/gallery/\(path)") }
    }

    static func first<T: Sendable>(_ urls: [URL], isolation: isolated (any Actor)? = #isolation,
                                   _ attempt: (URL) async throws -> T) async throws -> T {
        var last: Error = URLError(.badURL)
        for url in urls {
            try Task.checkCancellation()
            do {
                return try await attempt(url)
            } catch {
                if error is CancellationError || error is HardenedAccess.Denied || (error as? URLError)?.code == .cancelled {
                    throw error
                }
                last = error
            }
        }
        throw last
    }
}

/// 原下载源可能重定向到文件存储服务，固定的镜像地址不跟随重定向。
class DownloadRedirectPolicy: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest) async -> URLRequest? {
        guard HardenedAccess.internet, HardenedAccess.secureTarget(request.url), !ReleaseMirror.isMirror(response.url) else { return nil }
        return request
    }
}
