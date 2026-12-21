import Foundation
import os

extension DefaultTheme {
    // 自动安装始终要求官方签名，手动导入未签名外观的授权不适用于此处。
    static func verifiedEntry(_ json: URL, zip: URL) throws -> GalleryCatalog.Theme {
        let theme = try JSONDecoder().decode(GalleryCatalog.Theme.self, from: Data(contentsOf: json))
        guard theme.id == resourceName, theme.claimsOfficial else { throw OnlineGalleryError.signatureMismatch }
        guard (1...ThemeArchive.limit).contains(theme.package.size),
              try zip.resourceValues(forKeys: [.fileSizeKey]).fileSize == theme.package.size
        else { throw OnlineGalleryError.sizeMismatch }
        guard try ThemeVerification.sha256Hex(Data(contentsOf: zip)) == theme.package.sha256.lowercased()
        else { throw OnlineGalleryError.hashMismatch }
        return theme
    }
}

extension ThemeLibraryStore {
    /// 新用户第一次打开设置：把内置的默认外观收入方寸画廊并应用（见 DefaultTheme）。
    /// 走画廊下载的同一流程：外观包必须对得上内置公钥签名，否则不装
    func installDefaultThemeIfPending(to settingsStore: SettingsStore) {
        let dir = settingsStore.userDataDir
        guard DefaultTheme.isPending(dir) else { return }
        let log = Logger(subsystem: "izumiii.suzu.settings", category: "default-theme")
        guard let zip = Bundle.main.url(forResource: DefaultTheme.resourceName, withExtension: "zip"),
              let json = Bundle.main.url(forResource: DefaultTheme.resourceName, withExtension: "json") else {
            log.error("default theme resources missing")
            return
        }
        let root = themesRoot
        Task {
            do {
                let theme = try await Task.detached(priority: .userInitiated) {
                    try DefaultTheme.verifiedEntry(json, zip: zip)
                }.value
                let existing = localItem(for: theme, compute: true)
                let item = try await Task.detached(priority: .userInitiated) {
                    try Self.installGalleryPackage(zip, theme: theme, root: root, existing: existing)
                }.value
                invalidateCaches(for: item.id)
                refresh()
                // 装的过程中用户已经改了外观：只收进画廊，不覆盖
                guard !FileManager.default.fileExists(atPath: dir.appendingPathComponent(AppearanceSettings.fileName).path) else { return }
                apply(item, to: settingsStore, toastPrefix: String(localized: "已应用默认外观"))
            } catch {
                log.error("default theme install failed: \(error.localizedDescription, privacy: .private)")
            }
        }
    }
}
