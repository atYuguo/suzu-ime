import CryptoKit
import Foundation

// MARK: - 上游版本号与可选的 Hardened 修订号

struct SemanticVersion: Comparable, Codable, Sendable, Hashable, CustomStringConvertible {
    let major: Int
    let minor: Int
    let patch: Int
    let revision: Int

    var description: String {
        let base = "\(major).\(minor).\(patch)"
        return revision == 0 ? base : "\(base).\(revision)"
    }

    init(major: Int, minor: Int, patch: Int = 0, revision: Int = 0) {
        self.major = major
        self.minor = minor
        self.patch = patch
        self.revision = revision
    }

    // 三段版本的更新缓存不含 revision，升级后保留原有检查偏好。
    init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        major = try values.decode(Int.self, forKey: .major)
        minor = try values.decode(Int.self, forKey: .minor)
        patch = try values.decode(Int.self, forKey: .patch)
        revision = try values.decodeIfPresent(Int.self, forKey: .revision) ?? 0
    }

    /// 从版本串、tag 名或安装包名中提取第一组语义化版本号（如 "0.2.1"、"macos-v0.3.0"、"suzu-macos-0.3.1.pkg"）。
    /// 画廊每张卡片都要比版本，正则只编译一次
    private static let versionRegex = try? NSRegularExpression(pattern: #"(?:^|[^0-9])v?(\d+)\.(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:$|[^0-9])"#)

    static func parse(_ raw: String) -> SemanticVersion? {
        guard let regex = versionRegex,
              let match = regex.firstMatch(in: raw, range: NSRange(raw.startIndex..., in: raw)),
              let r1 = Range(match.range(at: 1), in: raw),
              let r2 = Range(match.range(at: 2), in: raw),
              let major = Int(raw[r1]),
              let minor = Int(raw[r2])
        else { return nil }
        func component(_ index: Int) -> Int? {
            let range = match.range(at: index)
            if range.location == NSNotFound { return 0 }
            return Range(range, in: raw).flatMap { Int(raw[$0]) }
        }
        guard let patch = component(3), let revision = component(4) else { return nil }
        return SemanticVersion(major: major, minor: minor, patch: patch, revision: revision)
    }

    static func < (lhs: SemanticVersion, rhs: SemanticVersion) -> Bool {
        if lhs.major != rhs.major { return lhs.major < rhs.major }
        if lhs.minor != rhs.minor { return lhs.minor < rhs.minor }
        if lhs.patch != rhs.patch { return lhs.patch < rhs.patch }
        return lhs.revision < rhs.revision
    }
}

// MARK: - Release 信息与持久化状态

struct GitHubReleaseInfo: Codable, Equatable, Sendable {
    let tagName: String
    let version: SemanticVersion
    let title: String
    let notes: String
    let htmlURL: URL
    let assetName: String
    let assetURL: URL
    let assetSize: Int64
    let assetSHA256: String?
    let publishedAt: String?
}

struct UpdateState: Codable, Equatable, Sendable {
    var autoCheckEnabled: Bool = true
    var lastCheckedAt: Date?
    var lastNotifiedVersion: String?
    var lastNotifiedAt: Date?
    var skippedVersion: String?
    var cachedLatest: GitHubReleaseInfo?

    // 分开保存两个发布渠道的缓存，首次启动只继承原版的自动检查偏好。
    static var fileName: String { AppUpdater.devReleasesAPI == nil ? "update_state.hardened.json" : "update_state.dev.json" }

    static func load(from userDataDir: URL) -> UpdateState {
        let url = userDataDir.appendingPathComponent(fileName)
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        if let data = try? Data(contentsOf: url), var state = try? decoder.decode(UpdateState.self, from: data) {
            if let cached = state.cachedLatest, !AppUpdater.accepts(cached) { state.cachedLatest = nil }
            return state
        }
        struct Preference: Decodable { let autoCheckEnabled: Bool }
        if AppUpdater.devReleasesAPI == nil,
           let data = try? Data(contentsOf: userDataDir.appendingPathComponent("update_state.json")),
           let old = try? decoder.decode(Preference.self, from: data) {
            return UpdateState(autoCheckEnabled: old.autoCheckEnabled)
        }
        return UpdateState()
    }

    func save(to userDataDir: URL) {
        try? FileManager.default.createDirectory(at: userDataDir, withIntermediateDirectories: true)
        let url = userDataDir.appendingPathComponent(Self.fileName)
        let tmp = url.appendingPathExtension("tmp")
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        guard let data = try? encoder.encode(self) else { return }
        do {
            try data.write(to: tmp, options: .atomic)
            _ = try FileManager.default.replaceItemAt(url, withItemAt: tmp)
        } catch {
            try? FileManager.default.removeItem(at: tmp)
        }
    }
}

// MARK: - 更新检查与下载核心

enum AppUpdaterError: LocalizedError {
    case httpStatus(Int)
    case integrityMismatch
    case invalidPackage

    var errorDescription: String? {
        switch self {
        case .httpStatus(let code):
            return String(localized: "GitHub 返回 HTTP \(code)，请稍后重试。")
        case .integrityMismatch:
            return String(localized: "安装包校验失败，请重新下载。")
        case .invalidPackage:
            return String(localized: "下载的安装包不完整，请重试。")
        }
    }
}

enum AppUpdater {
    private static let maxPackageBytes: Int64 = 1024 * 1024 * 1024
    private static let repository = "atYuguo/suzu-ime"
    static let repoWebURL = "https://github.com/\(repository)"
    static let githubReleasesAPI = URL(string: "https://api.github.com/repos/\(repository)/releases?per_page=20")!
    /// 实际查询的发布列表地址。正式构建固定为 GitHub；Debug 构建可用环境变量 SUZU_DEV_RELEASES_API
    /// （只认本机地址，例如 http://127.0.0.1:8766/releases）换成本机假发布服务，走查“检查更新 → 弹窗 → 下载安装”。
    static var releasesAPI: URL { devReleasesAPI ?? githubReleasesAPI }

    static var devReleasesAPI: URL? {
        #if DEBUG
        if let value = ProcessInfo.processInfo.environment["SUZU_DEV_RELEASES_API"],
           let url = URL(string: value), url.scheme == "http" || url.scheme == "https",
           url.host == "127.0.0.1" || url.host == "localhost" {
            return url
        }
        #endif
        return nil
    }
    static let releasesPageURL = URL(string: "\(repoWebURL)/releases")!
    static let stateChangedNotification = Notification.Name("izumiii.suzu.inputmethod.Suzu.updateStateChanged")
    static let openUpdateSheetNotification = Notification.Name("izumiii.suzu.inputmethod.Suzu.openUpdateSheet")

    /// 自动检查间隔：每天最多一次
    static let checkInterval: TimeInterval = 24 * 3600
    /// 同一新版本的系统通知冷却期：每 3 天最多提醒一次（应用内仍持续显示）
    static let notifyInterval: TimeInterval = 3 * 24 * 3600

    /// 输入法进程换上新版核心后，以新版本为准（Info.plist 是启动时的缓存）。
    nonisolated(unsafe) static var runningVersionOverride: String?

    static func bundleVersion(from info: [String: Any]) -> String? {
        info["SuzuReleaseVersion"] as? String ?? info["CFBundleShortVersionString"] as? String
    }

    static var currentVersion: SemanticVersion {
        let raw = runningVersionOverride ?? bundleVersion(from: Bundle.main.infoDictionary ?? [:]) ?? "0.0.0"
        return SemanticVersion.parse(raw) ?? SemanticVersion(major: 0, minor: 0, patch: 0)
    }

    static func shouldAutoCheck(state: UpdateState, now: Date = Date()) -> Bool {
        guard state.autoCheckEnabled else { return false }
        guard let last = state.lastCheckedAt else { return true }
        return now.timeIntervalSince(last) >= checkInterval
    }

    static func shouldNotify(release: GitHubReleaseInfo, current: SemanticVersion, state: UpdateState, now: Date = Date()) -> Bool {
        guard release.version > current else { return false }
        let verStr = release.version.description
        if state.skippedVersion == verStr { return false }
        if state.lastNotifiedVersion == verStr, let lastAt = state.lastNotifiedAt {
            return now.timeIntervalSince(lastAt) >= notifyInterval
        }
        return true
    }

    static func hasAvailableUpdate(state: UpdateState, current: SemanticVersion = currentVersion) -> GitHubReleaseInfo? {
        guard let latest = state.cachedLatest, latest.version > current else { return nil }
        if state.skippedVersion == latest.version.description { return nil }
        return latest
    }

    static func postStateChanged() {
        DistributedNotificationCenter.default().postNotificationName(
            stateChangedNotification, object: nil, userInfo: nil, deliverImmediately: true
        )
    }

    static func postOpenUpdateSheet() {
        DistributedNotificationCenter.default().postNotificationName(
            openUpdateSheetNotification, object: nil, userInfo: nil, deliverImmediately: true
        )
    }

    // MARK: - GitHub API 解析

    private struct RawRelease: Decodable {
        struct Asset: Decodable {
            let name: String
            let size: Int64
            let digest: String?
            let browser_download_url: URL
        }

        let tag_name: String
        let name: String?
        let body: String?
        let html_url: URL
        let draft: Bool
        let prerelease: Bool
        let published_at: String?
        let assets: [Asset]
    }

    /// 从 GitHub Releases 列表 JSON 中选出版本号最高的 macOS 正式版（自动忽略 Android/Windows/草稿/预发布）。
    static func selectLatestMacRelease(from data: Data) throws -> GitHubReleaseInfo? {
        let releases = try JSONDecoder().decode([RawRelease].self, from: data)
        var best: GitHubReleaseInfo?

        for rel in releases where !rel.draft && !rel.prerelease {
            let tagLower = rel.tag_name.lowercased()
            let isMacTag = tagLower.hasPrefix("macos-") || tagLower.hasPrefix("mac-")

            let macAsset = rel.assets.first(where: { isMacPackage($0.name, preferPkg: true, allowAnyPkg: isMacTag) })
                ?? rel.assets.first(where: { isMacPackage($0.name, preferPkg: false, allowAnyPkg: isMacTag) })
            guard let asset = macAsset else { continue }

            // 优先从安装包名解析版本号（适配多平台共发同一 Release 时文件名带独立版本号的情况）
            guard let ver = SemanticVersion.parse(asset.name) ?? SemanticVersion.parse(rel.tag_name) else { continue }

            let sha256: String?
            if let digest = asset.digest, digest.lowercased().hasPrefix("sha256:") {
                let hex = String(digest.dropFirst("sha256:".count)).trimmingCharacters(in: .whitespacesAndNewlines)
                sha256 = hex.count == 64 ? hex.lowercased() : nil
            } else {
                sha256 = nil
            }

            let info = GitHubReleaseInfo(
                tagName: rel.tag_name,
                version: ver,
                title: (rel.name?.isEmpty == false ? rel.name! : rel.tag_name),
                notes: (rel.body ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                htmlURL: rel.html_url,
                assetName: asset.name,
                assetURL: asset.browser_download_url,
                assetSize: asset.size,
                assetSHA256: sha256,
                publishedAt: rel.published_at
            )
            guard accepts(info) else { continue }
            if best == nil || info.version > best!.version {
                best = info
            }
        }
        return best
    }

    private static func isMacPackage(_ name: String, preferPkg: Bool, allowAnyPkg: Bool) -> Bool {
        let lower = name.lowercased()
        let isPkg = lower.hasSuffix(".pkg")
        let isDmg = lower.hasSuffix(".dmg")
        if preferPkg && !isPkg { return false }
        if !preferPkg && !isDmg { return false }
        if allowAnyPkg { return true }
        return lower.contains("macos") || lower.contains("mac-") || lower.contains("-mac.")
    }

    /// 先读公开发布页 releases/latest 的跳转得到最新正式版的 tag，本地比较版本号；只有发现新版本才调用 API 取更新说明与附件。
    /// 未登录的 API 每个地址每小时 60 次，共用出口的用户很快用完：API 返回 403、429 时按命名规则拼出安装包地址，哈希读同名 .sha256。
    /// 发布页读不到时退回只用 API。
    static func fetchLatestRelease(currentVersion: SemanticVersion = currentVersion) async throws -> GitHubReleaseInfo? {
        try HardenedAccess.requireInternet()
        let page = devReleasesAPI == nil ? try? await latestTagFromReleasePage(currentVersion: currentVersion) : nil
        if let page, let probe = fallbackRelease(tag: page.tag, pageURL: page.url, sha256: nil, size: 0),
           probe.version <= currentVersion {
            return probe
        }

        try HardenedAccess.requireInternet()
        var req = URLRequest(url: releasesAPI)
        req.timeoutInterval = 15
        req.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        req.setValue("Suzu-macOS/\(currentVersion.description)", forHTTPHeaderField: "User-Agent")

        let (data, response) = try await HardenedAccess.metadata(req, limit: 8 * 1024 * 1024)
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            if http.statusCode == 403 || http.statusCode == 429, let page,
               let release = try? await releaseFromAssetNames(tag: page.tag, pageURL: page.url, currentVersion: currentVersion) {
                return release
            }
            throw AppUpdaterError.httpStatus(http.statusCode)
        }
        return try selectLatestMacRelease(from: data)
    }

    // MARK: - API 限流时的备用路径

    /// 发布页 releases/latest 跳转地址里的 tag；不是本仓库的发布页时返回 nil。
    static func tagOfReleaseURL(_ url: URL) -> String? {
        let tag = url.lastPathComponent
        guard let version = SemanticVersion.parse(tag), tag == "Hardened-v\(version)",
              url.absoluteString == "\(repoWebURL)/releases/tag/\(tag)" else { return nil }
        return tag
    }

    /// .sha256 文件（“哈希  文件名”）里的哈希。
    static func sha256FromChecksumFile(_ text: String, assetName: String) -> String? {
        let fields = text.split(whereSeparator: { $0.isWhitespace })
        guard fields.count == 2, fields[1] == assetName else { return nil }
        let hex = fields[0].lowercased()
        return hex.count == 64 && hex.allSatisfy({ $0.isHexDigit }) ? hex : nil
    }

    /// API、缓存和下载入口共用同一套标签、附件和摘要规则。
    static func accepts(_ release: GitHubReleaseInfo) -> Bool {
        if devReleasesAPI != nil { return true }
        guard (0...maxPackageBytes).contains(release.assetSize),
              let digest = release.assetSHA256, digest.count == 64, digest.allSatisfy({ $0.isHexDigit }),
              let expected = fallbackRelease(tag: release.tagName, pageURL: release.htmlURL, sha256: digest, size: release.assetSize)
        else { return false }
        return release.version == expected.version && release.assetName == expected.assetName
            && release.assetURL.absoluteString == expected.assetURL.absoluteString
    }

    static func fallbackRelease(tag: String, pageURL: URL, sha256: String?, size: Int64) -> GitHubReleaseInfo? {
        guard tagOfReleaseURL(pageURL) == tag, let ver = SemanticVersion.parse(tag) else { return nil }
        let name = "suzu-macos-v\(ver.description).pkg"
        guard let assetURL = URL(string: "\(repoWebURL)/releases/download/\(tag)/\(name)") else { return nil }
        return GitHubReleaseInfo(tagName: tag, version: ver, title: tag, notes: "", htmlURL: pageURL,
                                 assetName: name, assetURL: assetURL, assetSize: size, assetSHA256: sha256, publishedAt: nil)
    }

    /// releases/latest 跳转（不跟过去）里的 tag。发布页本身跳过草稿与预发布，也不计入 API 次数。
    static func latestTagFromReleasePage(currentVersion: SemanticVersion) async throws -> (tag: String, url: URL)? {
        try HardenedAccess.requireInternet()
        var head = URLRequest(url: URL(string: "\(repoWebURL)/releases/latest")!)
        head.httpMethod = "HEAD"
        head.timeoutInterval = 15
        head.setValue("Suzu-macOS/\(currentVersion.description)", forHTTPHeaderField: "User-Agent")
        let (_, resp) = try await HardenedAccess.network.data(for: head, delegate: HardenedAccess.NoRedirect())
        guard let http = resp as? HTTPURLResponse, (300...399).contains(http.statusCode),
              let loc = http.value(forHTTPHeaderField: "Location"), let url = URL(string: loc),
              let tag = tagOfReleaseURL(url) else { return nil }
        return (tag, url)
    }

    /// API 限流时：取同名 .sha256 与安装包大小，下载地址走 github.com。没有 .sha256 就当作这一版没有 macOS 包。
    static func releaseFromAssetNames(tag: String, pageURL: URL, currentVersion: SemanticVersion) async throws -> GitHubReleaseInfo? {
        guard let probe = fallbackRelease(tag: tag, pageURL: pageURL, sha256: nil, size: 0) else { return nil }
        let ua = "Suzu-macOS/\(currentVersion.description)"
        try HardenedAccess.requireInternet()
        var shaReq = URLRequest(url: probe.assetURL.appendingPathExtension("sha256"))
        shaReq.timeoutInterval = 15
        shaReq.setValue(ua, forHTTPHeaderField: "User-Agent")
        let (shaData, shaResp) = try await HardenedAccess.metadata(shaReq, limit: 4096, asset: true)
        guard let shaHTTP = shaResp as? HTTPURLResponse, shaHTTP.statusCode == 200,
              let sha = sha256FromChecksumFile(String(decoding: shaData, as: UTF8.self), assetName: probe.assetName) else { return nil }

        try HardenedAccess.requireInternet()
        var sizeReq = URLRequest(url: probe.assetURL)
        sizeReq.httpMethod = "HEAD"
        sizeReq.timeoutInterval = 15
        sizeReq.setValue(ua, forHTTPHeaderField: "User-Agent")
        let resp = try? await HardenedAccess.network.data(for: sizeReq, delegate: HardenedAccess.AssetRedirect()).1 as? HTTPURLResponse
        let size = resp?.statusCode == 200 ? max(resp?.expectedContentLength ?? 0, 0) : 0
        return fallbackRelease(tag: tag, pageURL: pageURL, sha256: sha, size: size)
    }

    /// 流式下载安装包到缓存目录，实时汇报进度并核对大小与 SHA-256。
    static func downloadPackage(
        release: GitHubReleaseInfo,
        progress: @escaping @Sendable (Int64, Int64) -> Void
    ) async throws -> URL {
        guard accepts(release), let digest = release.assetSHA256 else { throw AppUpdaterError.integrityMismatch }
        try HardenedAccess.requireInternet()
        let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("izumiii.suzu.settings/updates", isDirectory: true)
        try FileManager.default.createDirectory(at: caches, withIntermediateDirectories: true)

        let safeName = (release.assetName as NSString).lastPathComponent
        let dest = caches.appendingPathComponent(safeName)
        // 只留本次下载的安装包：以前下载过的版本和中断留下的半截文件都清掉，免得每次升级多占一份空间
        for old in (try? FileManager.default.contentsOfDirectory(at: caches, includingPropertiesForKeys: nil)) ?? []
            where old.lastPathComponent != safeName {
            try? FileManager.default.removeItem(at: old)
        }
        let part = caches.appendingPathComponent(UUID().uuidString).appendingPathExtension("part")
        defer { try? FileManager.default.removeItem(at: part) }

        var req = URLRequest(url: release.assetURL)
        req.timeoutInterval = 60
        req.setValue("Suzu-macOS/\(currentVersion.description)", forHTTPHeaderField: "User-Agent")

        let (bytes, response) = try await HardenedAccess.network.bytes(for: req, delegate: HardenedAccess.AssetRedirect())
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            throw AppUpdaterError.httpStatus(http.statusCode)
        }

        let expectedTotal = release.assetSize > 0 ? release.assetSize : response.expectedContentLength
        guard expectedTotal <= maxPackageBytes, response.expectedContentLength < 0 || expectedTotal == response.expectedContentLength
        else { throw AppUpdaterError.invalidPackage }
        let limit = expectedTotal > 0 ? expectedTotal : maxPackageBytes
        FileManager.default.createFile(atPath: part.path, contents: nil)
        let handle = try FileHandle(forWritingTo: part)
        defer { try? handle.close() }

        var hasher = SHA256()
        var received: Int64 = 0
        var chunk = Data()
        chunk.reserveCapacity(64 * 1024)
        var lastReported: Int64 = 0

        func flush() throws {
            try Task.checkCancellation()
            try HardenedAccess.requireInternet()
            guard received + Int64(chunk.count) <= limit else { throw AppUpdaterError.invalidPackage }
            try handle.write(contentsOf: chunk)
            hasher.update(data: chunk)
            received += Int64(chunk.count)
            chunk.removeAll(keepingCapacity: true)
        }
        for try await byte in bytes {
            chunk.append(byte)
            if chunk.count >= 64 * 1024 {
                try flush()
                if received - lastReported >= 128 * 1024 {
                    lastReported = received
                    progress(received, expectedTotal)
                }
            }
        }
        if !chunk.isEmpty { try flush() }
        try handle.close()
        try Task.checkCancellation()
        guard received > 0, expectedTotal <= 0 || received == expectedTotal else { throw AppUpdaterError.invalidPackage }
        let actual = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        guard actual == digest.lowercased() else { throw AppUpdaterError.integrityMismatch }
        progress(received, expectedTotal)

        if FileManager.default.fileExists(atPath: dest.path) {
            try? FileManager.default.removeItem(at: dest)
        }
        try FileManager.default.moveItem(at: part, to: dest)
        return dest
    }
}
