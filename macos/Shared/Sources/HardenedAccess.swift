import Foundation

/// 输入法与设置进程共享的本机偏好，不参与设备同步或设置导入。
enum HardenedAccess {
    static let internetKey = "internetEnabled"
    static let bluetoothKey = "bluetoothSyncEnabled"
    static var bluetoothSync: Bool {
        get { preferences.bool(forKey: bluetoothKey) }
        set { preferences.set(newValue, forKey: bluetoothKey) }
    }
    static let galleryKey = "onlineGalleryEnabled"
    static let unsignedKey = "allowUnsignedThemes"
    static var preferences: UserDefaults { UserDefaults(suiteName: "izumiii.suzu.hardened")! }
    static var internet: Bool { preferences.bool(forKey: internetKey) }
    static var allowUnsigned: Bool { preferences.bool(forKey: unsignedKey) }

    enum Denied: LocalizedError {
        case offline, gallery, unsigned
        var errorDescription: String? {
            switch self {
            case .offline: return "互联网访问已关闭。请在“高级与诊断”中开启。"
            case .gallery: return "在线画廊已关闭。请在“方寸画廊”中开启。"
            case .unsigned: return "外观包未签名。如信任来源，请在“方寸画廊”中允许安装未签名外观。"
            }
        }
    }

    /// 不保存网络缓存、Cookie 或站点凭据，下载地址可能含有临时访问参数。
    static var networkConfiguration: URLSessionConfiguration {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.urlCache = nil
        return config
    }

    static let network = URLSession(configuration: networkConfiguration)

    static func secureTarget(_ url: URL?) -> Bool {
        guard let url, url.scheme?.lowercased() == "https", let host = url.host, !host.isEmpty else { return false }
        return url.user == nil && url.password == nil
    }

    final class AssetRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? {
            internet && secureTarget(request.url) ? request : nil
        }
    }

    final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }

    /// 在读取时限制名录和更新元数据的长度，不能等整份响应已进内存再判断。
    static func metadata(_ request: URLRequest, limit: Int, asset: Bool = false) async throws -> (Data, URLResponse) {
        try requireInternet()
        let policy: any URLSessionTaskDelegate = asset ? AssetRedirect() : NoRedirect()
        let (bytes, response) = try await network.bytes(for: request, delegate: policy)
        guard response.expectedContentLength <= limit else { throw URLError(.dataLengthExceedsMaximum) }
        var data = Data()
        for try await byte in bytes {
            guard data.count < limit else { throw URLError(.dataLengthExceedsMaximum) }
            if data.count % 65536 == 0 { try requireInternet() }
            data.append(byte)
        }
        return (data, response)
    }

    static func requireInternet(gallery: Bool = false) throws {
        guard internet else { throw Denied.offline }
        if gallery && !preferences.bool(forKey: galleryKey) { throw Denied.gallery }
    }
}
