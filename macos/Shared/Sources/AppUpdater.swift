import CryptoKit
import Foundation

// MARK: - 上游版本号与 NV-Hardened 修订号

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

    // 旧主题仍用两段或三段版本。NV-Hardened 的应用更新必须有正数修订号。
    var isNVRelease: Bool {
        (1...65535).contains(revision) && [major, minor, patch].allSatisfy { (0...65535).contains($0) }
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

    static let fileName = "update_state.nv-hardened.json"

    static func load(from userDataDir: URL) -> UpdateState {
        let url = userDataDir.appendingPathComponent(fileName)
        guard let data = try? Data(contentsOf: url) else {
            // 首次使用只沿用关闭自动检查的选择，不读取其他发布通道的缓存、跳过记录或节流时间。
            struct Preference: Decodable { let autoCheckEnabled: Bool }
            for name in ["update_state.hardened.json", "update_state.json"] {
                if let data = try? Data(contentsOf: userDataDir.appendingPathComponent(name)),
                   let old = try? JSONDecoder().decode(Preference.self, from: data), !old.autoCheckEnabled {
                    return UpdateState(autoCheckEnabled: false)
                }
            }
            return UpdateState()
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        var state = (try? decoder.decode(UpdateState.self, from: data)) ?? UpdateState()
        if let cached = state.cachedLatest, !AppUpdater.trusted(cached) { state.cachedLatest = nil }
        return state
    }

    func save(to userDataDir: URL) {
        try? FileManager.default.createDirectory(at: userDataDir, withIntermediateDirectories: true)
        let url = userDataDir.appendingPathComponent(Self.fileName)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        try? encoder.encode(self).write(to: url, options: .atomic)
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
    static let githubReleasesAPI = NVReleaseChannel.list(page: 1)
    static let repoWebURL = "https://github.com/atYuguo/suzu-ime"
    static let releasesPageURL = URL(string: "\(repoWebURL)/releases?q=NV-Hardened-v")!
    static let stateChangedNotification = Notification.Name("izumiii.suzu.inputmethod.Suzu.updateStateChanged")
    static let openUpdateSheetNotification = Notification.Name("izumiii.suzu.inputmethod.Suzu.openUpdateSheet")

    /// 自动检查间隔：每 6 小时一次；睡眠唤醒后 2 小时起补查；打开设置窗口时 1 小时起顺手查
    static let checkInterval: TimeInterval = 6 * 3600
    static let wakeCheckInterval: TimeInterval = 2 * 3600
    static let settingsLaunchCheckInterval: TimeInterval = 3600
    /// 同一新版本的系统通知冷却期：每 3 天最多提醒一次（新版本号不受旧版冷却限制，应用内仍持续显示）
    static let notifyInterval: TimeInterval = 3 * 24 * 3600

    /// 输入法进程换上新版核心后，以新版本为准（Info.plist 是启动时的缓存）。
    nonisolated(unsafe) static var runningVersionOverride: String?

    static var currentVersion: SemanticVersion {
        let raw = runningVersionOverride
            ?? Bundle.main.infoDictionary?["SuzuReleaseVersion"] as? String
            ?? Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0.0.0"
        return SemanticVersion.parse(raw) ?? SemanticVersion(major: 0, minor: 0, patch: 0)
    }

    static func shouldAutoCheck(state: UpdateState, now: Date = Date(), interval: TimeInterval = checkInterval) -> Bool {
        guard state.autoCheckEnabled else { return false }
        guard let last = state.lastCheckedAt else { return true }
        return now.timeIntervalSince(last) >= interval
    }

    static func shouldNotify(release: GitHubReleaseInfo, current: SemanticVersion, state: UpdateState, now: Date = Date()) -> Bool {
        guard trusted(release), release.version > current else { return false }
        let verStr = release.version.description
        if state.skippedVersion == verStr { return false }
        if state.lastNotifiedVersion == verStr, let lastAt = state.lastNotifiedAt {
            return now.timeIntervalSince(lastAt) >= notifyInterval
        }
        return true
    }

    static func hasAvailableUpdate(state: UpdateState, current: SemanticVersion = currentVersion) -> GitHubReleaseInfo? {
        guard let latest = state.cachedLatest, trusted(latest), latest.version > current else { return nil }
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
            guard let ver = SemanticVersion.parse(rel.tag_name), ver.isNVRelease,
                  rel.tag_name == "NV-Hardened-v\(ver)" else { continue }
            // Windows 和 macOS 分开发布。只有该标签自己的 macOS 安装包就绪后才参与比较。
            let packages = rel.assets.filter { $0.name == "suzu-macos-v\(ver).pkg" }
            guard packages.count == 1, let asset = packages.first,
                  let digest = asset.digest, digest.hasPrefix("sha256:") else { continue }
            let sha256 = String(digest.dropFirst("sha256:".count)).lowercased()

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
            guard trusted(info) else { continue }
            if best == nil || info.version > best!.version {
                best = info
            }
        }
        return best
    }

    /// Validate the API response, persisted state and download request independently.
    static func trusted(_ release: GitHubReleaseInfo) -> Bool {
        let tag = "NV-Hardened-v\(release.version)"
        let name = "suzu-macos-v\(release.version).pkg"
        guard release.version.isNVRelease, release.tagName == tag, release.assetName == name, release.assetSize > 0,
              release.htmlURL.absoluteString == "\(repoWebURL)/releases/tag/\(tag)",
              release.assetURL.absoluteString == "\(repoWebURL)/releases/download/\(tag)/\(name)",
              let digest = release.assetSHA256 else { return false }
        return digest.utf8.count == 64 && digest.allSatisfy { $0.isASCII && $0.isHexDigit }
    }

    static func fetchLatestRelease(currentVersion: SemanticVersion = currentVersion) async throws -> GitHubReleaseInfo? {
        // 同一个仓库也有其他渠道和只发布 Windows 的版本。只翻固定地址，不跟随响应中的 URL。
        for page in NVReleaseChannel.pages {
            var req = URLRequest(url: NVReleaseChannel.list(page: page), timeoutInterval: 15)
            req.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
            req.setValue("Suzu-macOS/\(currentVersion.description)", forHTTPHeaderField: "User-Agent")
            let (data, response) = try await ReadOnlyHTTP.data(for: req, purpose: .update)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                throw AppUpdaterError.httpStatus((response as? HTTPURLResponse)?.statusCode ?? 0)
            }
            if let release = try selectLatestMacRelease(from: data) { return release }
            guard http.value(forHTTPHeaderField: "Link")?.contains("rel=\"next\"") == true else { break }
        }
        return nil
    }

    static func downloadPackage(
        release: GitHubReleaseInfo,
        progress: @escaping @Sendable (Int64, Int64) -> Void
    ) async throws -> URL {
        guard trusted(release), release.version > currentVersion, let expectedSHA = release.assetSHA256 else { throw AppUpdaterError.invalidPackage }
        let gate = ReadOnlyHTTP(.package)
        var req = URLRequest(url: release.assetURL, timeoutInterval: 60)
        req.setValue("Suzu-macOS/\(currentVersion.description)", forHTTPHeaderField: "User-Agent")
        try gate.check(req)
        let session = URLSession(configuration: ReadOnlyHTTP.configuration(), delegate: gate, delegateQueue: nil)
        let watch = gate.watch(session)
        defer { withExtendedLifetime(watch) { session.invalidateAndCancel() } }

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
        let part = dest.appendingPathExtension("part")
        try? FileManager.default.removeItem(at: part)

        let (bytes, response) = try await session.bytes(for: req)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw AppUpdaterError.invalidPackage
        }

        let expectedTotal = release.assetSize
        FileManager.default.createFile(atPath: part.path, contents: nil)
        let handle = try FileHandle(forWritingTo: part)
        defer { try? handle.close() }

        var hasher = SHA256()
        var received: Int64 = 0
        var chunk = Data()
        chunk.reserveCapacity(64 * 1024)
        var lastReported: Int64 = 0

        do {
            for try await byte in bytes {
                try Task.checkCancellation()
                chunk.append(byte)
                if chunk.count >= 64 * 1024 {
                    guard Int64(chunk.count) <= expectedTotal - received else { throw AppUpdaterError.invalidPackage }
                    try handle.write(contentsOf: chunk)
                    hasher.update(data: chunk)
                    received += Int64(chunk.count)
                    chunk.removeAll(keepingCapacity: true)
                    if received - lastReported >= 128 * 1024 {
                        lastReported = received
                        progress(received, expectedTotal)
                    }
                }
            }
            if !chunk.isEmpty {
                guard Int64(chunk.count) <= expectedTotal - received else { throw AppUpdaterError.invalidPackage }
                try handle.write(contentsOf: chunk)
                hasher.update(data: chunk)
                received += Int64(chunk.count)
            }
            progress(received, expectedTotal)
        } catch {
            try? FileManager.default.removeItem(at: part)
            throw error
        }

        guard received == release.assetSize else {
            try? FileManager.default.removeItem(at: part)
            throw AppUpdaterError.invalidPackage
        }

        let actual = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        guard actual == expectedSHA.lowercased() else {
            try? FileManager.default.removeItem(at: part)
            throw AppUpdaterError.integrityMismatch
        }

        if FileManager.default.fileExists(atPath: dest.path) {
            try? FileManager.default.removeItem(at: dest)
        }
        try FileManager.default.moveItem(at: part, to: dest)
        return dest
    }
}
