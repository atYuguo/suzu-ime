import AppKit
import SwiftUI

/// A single in-process view of device-local switches. Every transport reads the
/// persisted policy independently, including the input-method process.
@MainActor
final class NetworkPermissions: ObservableObject {
    static let shared = NetworkPermissions()
    @Published private(set) var policy = NetworkAccess.current

    func binding(_ key: WritableKeyPath<NetworkAccess, Bool>) -> Binding<Bool> {
        Binding(get: { self.policy[keyPath: key] }, set: { enabled in
            var next = NetworkAccess.current
            next[keyPath: key] = enabled
            do {
                try next.save()
                self.policy = next
            } catch {
                self.policy = NetworkAccess.current
                AppToast.shared.show(String(localized: "无法保存联网权限，设置未更改。"), .error)
            }
        })
    }
}

struct SyncPermissionsSection: View {
    @ObservedObject private var access = NetworkPermissions.shared

    var body: some View {
        Section {
            Toggle("允许蓝牙设备同步", isOn: access.binding(\.bluetooth))
            Toggle("允许 WebDAV 同步", isOn: access.binding(\.webDAV))
        } header: {
            Text("同步权限")
        } footer: {
            Text("两项权限彼此独立，不受外网开关影响。打开蓝牙同步后，同步页面会发现附近设备。WebDAV 仅通过 HTTPS 传输端到端加密的同步数据。启用后会沿用已有配对、服务器和自动同步设置。")
        }
    }
}

// MARK: - 高级与诊断

struct StatusView: View {
    @ObservedObject var store: SettingsStore
    @ObservedObject private var access = NetworkPermissions.shared
    @ObservedObject var models: ModelStore
    @ObservedObject var pleroma: PleromaStore

    var body: some View {
        VStack(spacing: 0) {
            SettingsForm {
                Section {
                    Toggle("允许外网访问", isOn: access.binding(\.internet))
                } header: {
                    Text("联网权限")
                } footer: {
                    Text("允许只读检查更新、探测线路和下载资源，并允许打开外部网页。应用更新只从 GitHub 的 atYuguo/suzu-ime 获取。关闭后，模型可经单次确认下载。")
                }
                SyncPermissionsSection()
                if access.policy.internet { NetworkRoutesSection() }

                Section("运行环境") {
                    LabeledContent("用户数据目录") {
                        Text(store.statusInfo.userDataDir.path)
                            .font(.pageCaption.monospaced())
                            .foregroundStyle(.secondary)
                            .textSelection(.disabled)
                    }
                    LabeledContent("推理模式") {
                        let status = InferenceStatus(store: models, pleroma: pleroma)
                        Text(status.summary)
                            .foregroundStyle(status.ready ? .green : status.enabled ? .orange : .secondary)
                    }
                    LabeledContent("AI 模型权重") {
                        if store.statusInfo.modelExists, let mb = store.statusInfo.modelSizeMB {
                            Text(store.statusInfo.modelIsSymlink
                                 ? "已就绪（\(String(format: "%.1f", mb)) MB，链接到其他目录）"
                                 : "已就绪（\(String(format: "%.1f", mb)) MB）")
                                .foregroundStyle(.green)
                        } else {
                            Text("未配置模型权重")
                                .foregroundStyle(.orange)
                        }
                    }
                    LabeledContent("模型词表") {
                        Text(store.statusInfo.vocabExists ? String(localized: "已就绪") : String(localized: "缺失"))
                            .foregroundStyle(store.statusInfo.vocabExists ? .green : .orange)
                    }
                    LabeledContent("辅助功能权限") {
                        switch AccessibilityStatus.read(userDataDir: store.statusInfo.userDataDir) {
                        case true?: Text("已允许").foregroundStyle(.green)
                        case false?: Text("未允许（候选不参考上下文）").foregroundStyle(.orange)
                        case nil: Text("尚无记录").foregroundStyle(.secondary)
                        }
                    }
                    LabeledContent("AI 排序") {
                        Text(store.statusInfo.breakerTripped ? String(localized: "出错，已暂停（可在输入法菜单恢复）") : String(localized: "正常"))
                            .foregroundStyle(store.statusInfo.breakerTripped ? .orange : .green)
                    }
                    LabeledContent("自定义候选映射") {
                        Text(String(localized: "\(store.statusInfo.emojiCount) 条"))
                            .monospacedDigit()
                            .foregroundStyle(.secondary)
                    }
                }

                Section {
                    HStack(spacing: 10) {
                        Button("导出设置…") { store.exportSettings() }
                        Button("导入设置…") { store.importSettings() }
                    }
                } header: {
                    Text("设置备份")
                } footer: {
                    Text("包含输入设置、快捷键、候选映射和外观，不含词库、个人习惯和模型。可用于重装或换电脑。")
                }

                Section("维护工具") {
                    LabeledContent {
                        HStack(spacing: 8) {
                            if store.isRebuildingIndex {
                                ProgressView().controlSize(.small)
                            }
                            Button("重建索引") { store.triggerRebuildIndex() }
                                .disabled(store.isRebuildingIndex)
                        }
                    } label: {
                        Text("词库索引")
                        Text("保留已学词和设置。")
                    }
                    HStack(spacing: 10) {
                        Button("打开数据目录") { NSWorkspace.shared.open(store.statusInfo.userDataDir) }
                        Button("打开日志目录") {
                            let target = FileManager.default.fileExists(atPath: store.statusInfo.logDir.path)
                                ? store.statusInfo.logDir : store.statusInfo.userDataDir
                            NSWorkspace.shared.open(target)
                        }
                    }
                }
            }

            Divider()
            HStack {
                Button("刷新状态") {
                    store.refreshStatus()
                    pleroma.refresh()
                }
                Spacer()
                Button("在本机备份用户数据") { store.triggerSyncFromStatus() }
            }
            .settingsColumn()
            .padding(.vertical, 12)
        }
        .onAppear {
            store.refreshStatus()
            pleroma.refresh()
        }
        .onReceive(DistributedNotificationCenter.default().publisher(
            for: Notification.Name("izumiii.suzu.inputmethod.Suzu.updateFinished")
        )) { _ in
            store.finishIndexRebuild(failed: false)
        }
        .onReceive(DistributedNotificationCenter.default().publisher(
            for: Notification.Name("izumiii.suzu.inputmethod.Suzu.updateFailed")
        )) { _ in
            store.finishIndexRebuild(failed: true)
        }
        .appToastClearance(56)   // 底部按钮栏
    }
}

// MARK: - 网络线路

@MainActor
private final class NetworkRouteMonitor: ObservableObject {
    static let shared = NetworkRouteMonitor()

    @Published private(set) var snapshot: NetworkRouteSnapshot
    private var observer: NSObjectProtocol?

    private init() {
        snapshot = NetworkRoutes.shared.snapshot
        observer = NotificationCenter.default.addObserver(
            forName: NetworkRoutes.changedNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                self?.snapshot = NetworkRoutes.shared.snapshot
            }
        }
    }

    func setResourceRoute(_ pref: ResourceRoutePreference) {
        NetworkRoutes.shared.setResourceRoute(pref)
    }

    func setModelRoute(_ pref: ModelRoutePreference) {
        NetworkRoutes.shared.setModelRoute(pref)
    }

    func probeNow() {
        Task { await NetworkRoutes.shared.probeAll() }
    }
}

private struct NetworkRoutesSection: View {
    @ObservedObject private var monitor = NetworkRouteMonitor.shared

    var body: some View {
        let snap = monitor.snapshot
        Section {
            Picker(selection: Binding(
                get: { snap.config.resourceRoute },
                set: { monitor.setResourceRoute($0) }
            )) {
                ForEach(ResourceRoutePreference.allCases) { pref in
                    Text(pref.title).tag(pref)
                }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text("资源下载线路")
                    if snap.config.resourceRoute == .auto, snap.lastProbedAt != nil {
                        Text("当前使用：\(snap.effectiveResourceEndpoint.displayName)")
                            .font(.pageCaption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .buttonStyle(.borderless)

            Picker(selection: Binding(
                get: { snap.config.modelRoute },
                set: { monitor.setModelRoute($0) }
            )) {
                ForEach(ModelRoutePreference.allCases) { pref in
                    Text(pref.title).tag(pref)
                }
            } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text("模型下载线路")
                    if snap.config.modelRoute == .auto, snap.lastProbedAt != nil {
                        Text("当前使用：\(snap.effectiveModelEndpoint.displayName)")
                            .font(.pageCaption)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .buttonStyle(.borderless)

            ForEach(RouteEndpoint.allCases) { endpoint in
                endpointRow(endpoint, status: snap.status(of: endpoint))
            }
        } header: {
            HStack {
                Text("网络线路")
                Spacer()
                if snap.isProbing {
                    ProgressView()
                        .controlSize(.small)
                } else {
                    Button("重新探测") { monitor.probeNow() }
                        .buttonStyle(.borderless)
                        .font(.pageSubheadline)
                }
            }
        } footer: {
            Text("所选线路不可用时自动切换。")
        }
    }

    private func endpointRow(_ endpoint: RouteEndpoint, status: RouteProbeStatus) -> some View {
        LabeledContent {
            statusBadge(status)
        } label: {
            HStack(spacing: 8) {
                Circle()
                    .fill(dotColor(status))
                    .frame(width: 7, height: 7)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(endpoint.displayName)
                    Text(endpoint.host)
                        .font(.pageCaption.monospaced())
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    @ViewBuilder
    private func statusBadge(_ status: RouteProbeStatus) -> some View {
        switch status {
        case .unknown:
            Text("未探测")
                .font(.pageCallout)
                .foregroundStyle(.secondary)
        case .probing:
            ProgressView()
                .controlSize(.small)
        case .reachable(let ms):
            Text("\(ms) ms")
                .font(.pageCallout.monospacedDigit())
                .foregroundStyle(ms < 400 ? .green : .orange)
        case .unreachable:
            Text("不可用")
                .font(.pageCallout)
                .foregroundStyle(.orange)
        }
    }

    private func dotColor(_ status: RouteProbeStatus) -> Color {
        switch status {
        case .reachable(let ms): return ms < 400 ? .green : .orange
        case .unreachable: return .orange
        case .probing, .unknown: return .secondary.opacity(0.45)
        }
    }
}
