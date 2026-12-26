import AppKit
import CryptoKit

/// 设置 App 下载完安装包后，交给独立的更新程序（macos/Updater）安装。两边共用这里的约定。
/// 只有装在用户目录的 Suzu 走这条路：安装不要管理员授权，直接装回原位置。装在 /Library 的交给系统安装器。
enum UpdateHandoff {
    struct Request: Equatable, Sendable {
        /// 下载好的安装包
        var package: URL
        /// 正在使用的 Suzu.app，更新后仍在这个位置
        var app: URL
        var version: String
        let sha256: String

        var arguments: [String] {
            ["--package", package.path, "--app", app.path, "--version", version, "--sha256", sha256]
        }

        init(package: URL, app: URL, version: String, sha256: String) {
            self.package = package
            self.app = app
            self.version = version
            self.sha256 = sha256.lowercased()
        }

        init?(arguments: [String]) {
            func value(_ name: String) -> String? {
                guard let index = arguments.firstIndex(of: name), arguments.indices.contains(index + 1) else { return nil }
                return arguments[index + 1]
            }
            guard let package = value("--package"), let app = value("--app"), let version = value("--version"),
                  let digest = value("--sha256"), digest.count == 64, digest.allSatisfy({ $0.isHexDigit })
            else { return nil }
            self.init(package: URL(fileURLWithPath: package), app: URL(fileURLWithPath: app), version: version, sha256: digest)
        }

        /// 更新进程接手或用户再次打开安装器时，磁盘上的文件可能已变。
        func matchesPackage() -> Bool {
            guard package.isFileURL, package.lastPathComponent == "suzu-macos-v\(version).pkg",
                  let values = try? package.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey]),
                  values.isRegularFile == true, values.isSymbolicLink != true, (values.fileSize ?? 0) > 0,
                  let file = try? FileHandle(forReadingFrom: package) else { return false }
            defer { try? file.close() }
            do {
                var hash = SHA256()
                while let chunk = try file.read(upToCount: 256 * 1024), !chunk.isEmpty {
                    hash.update(data: chunk)
                }
                return hash.finalize().map { String(format: "%02x", $0) }.joined() == sha256
            } catch { return false }
        }

        func verified() async -> Bool {
            await Task.detached(priority: .userInitiated) { matchesPackage() }.value
        }
    }

    /// Suzu.app/Contents/Helpers/SuzuSettings.app → Suzu.app
    static func suzuApp(containing helper: URL) -> URL {
        helper.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    }

    static func isInstalledForCurrentUser(_ app: URL, home: URL = FileManager.default.homeDirectoryForCurrentUser) -> Bool {
        app.standardizedFileURL.path == home.appendingPathComponent("Library/Input Methods/Suzu.app").standardizedFileURL.path
    }

    /// `installer -verboseR` 的进度行，如 "installer:%97.750000"
    static func progress(fromInstallerLine line: String) -> Double? {
        guard line.hasPrefix("installer:%"), let value = Double(line.dropFirst("installer:%".count)) else { return nil }
        return min(max(value, 0), 100)
    }

    /// 直接读磁盘上的版本号；Bundle 会缓存更新前的 Info.plist
    static func installedVersion(of app: URL) -> String? {
        guard let data = try? Data(contentsOf: app.appendingPathComponent("Contents/Info.plist")),
              let plist = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any]
        else { return nil }
        return plist["SuzuReleaseVersion"] as? String ?? plist["CFBundleShortVersionString"] as? String
    }

    /// 更新时结束过输入法进程。一直开着的个别应用（如微信）不会连上新进程，要重新打开，设置里据此提示
    static let restartedFlag = "--restarted"

    static func inputMethodProcesses() -> [pid_t] {
        NSRunningApplication.runningApplications(withBundleIdentifier: "izumiii.suzu.inputmethod.Suzu").map(\.processIdentifier)
    }

    static func allAlive(_ pids: [pid_t]) -> Bool {
        pids.allSatisfy { kill($0, 0) == 0 }
    }

    static func settingsApp(in app: URL) -> URL {
        app.appendingPathComponent("Contents/Helpers/SuzuSettings.app", isDirectory: true)
    }

    /// 更新会替换整个 Suzu.app，先把更新程序复制到缓存目录，再从那里运行。
    static func stageUpdater(from app: URL, caches: URL) throws -> URL {
        let fm = FileManager.default
        let folder = caches.appendingPathComponent("izumiii.suzu.settings/updater", isDirectory: true)
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let staged = folder.appendingPathComponent("SuzuUpdater.app", isDirectory: true)
        if fm.fileExists(atPath: staged.path) { try fm.removeItem(at: staged) }
        try fm.copyItem(at: app.appendingPathComponent("Contents/Helpers/SuzuUpdater.app"), to: staged)
        return staged
    }
}
