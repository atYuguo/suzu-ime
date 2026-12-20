import Foundation

/// 输入法与设置进程共享的本机偏好，不参与 Rime 同步或设置导入。
enum HardenedAccess {
    static let internetKey = "internetEnabled"
    static let galleryKey = "onlineGalleryEnabled"
    static let unsignedKey = "allowUnsignedThemes"
    static var preferences: UserDefaults { UserDefaults(suiteName: "izumiii.suzu.hardened")! }
    static var internet: Bool { preferences.bool(forKey: internetKey) }
    static var allowUnsigned: Bool { preferences.bool(forKey: unsignedKey) }

    enum Denied: LocalizedError {
        case offline, gallery, unsigned
        var errorDescription: String? {
            switch self {
            case .offline: return "互联网访问已关闭。请在“状态与诊断”中开启。"
            case .gallery: return "在线画廊已关闭。请在“方寸画廊”中开启。"
            case .unsigned: return "外观包未签名。如信任来源，请在“方寸画廊”中允许安装未签名外观。"
            }
        }
    }

    final class NoRedirect: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }

    static func requireInternet(gallery: Bool = false) throws {
        guard internet else { throw Denied.offline }
        if gallery && !preferences.bool(forKey: galleryKey) { throw Denied.gallery }
    }
}
