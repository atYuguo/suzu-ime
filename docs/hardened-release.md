# Hardened 桌面版发布与更新

## 安装和切换

从 [atYuguo/suzu-ime 的 Releases](https://github.com/atYuguo/suzu-ime/releases) 选择 `Hardened-vX.Y.Z.N` 正式版。前三段沿用上游版本，第四段是 Hardened 修订号。从上游切换或从 Hardened v2.1.0 升级时，请手动安装对应平台的安装包并重启输入法及设置程序。新版客户端可以识别后续四段版本。

## Hardened v3.3.0.1

基于[上游 3.3.0](https://github.com/1zumiii/suzu-ime/commit/7a7ecc3760a6d73322b91f11904ee7d883bd493b) 和随后两次 README 更新，合入至 [`3d2e6b0`](https://github.com/1zumiii/suzu-ime/commit/3d2e6b083b17f7be687e4c3de45da2ed6d0e31c8)。从 2.3.0 基线起，共合入上游 222 个提交。Hardened 仅发布桌面版。Android 客户端目录与上游一致，跨平台共享核心包含本次修复。

- **输入引擎** Suzu 负责拼音切分、查词、组句、个人词汇学习和配置合并，不再加载 librime。继续使用兼容 Rime 的方案、词典与白霜词库包。首次迁移时以只读方式导入旧用户词库。
- **同步** 新版使用蓝牙，需双方升级至 3.0.0 或更高版本。桌面版不继承旧版局域网权限，也不会因存在配对记录而启动蓝牙。候选映射仍需按设备单独授权。
- **外观** 场景描述和引用的 3D 模型计入外观包签名。MCP 主题设计工具默认关闭，授权独立于上游版本和互联网开关。第三方客户端的数据处理由其自身设置决定。
- **模型** 综合增强组合使用 PG200 与 Sophia。输入引擎加载设置页管理的单模型或组合前，按随包名录核对每份权重及词表的大小和 SHA-256。旧配置缺少摘要时也会核验，无需先打开设置。校验失败时不会加载损坏的模型，仍可使用词库候选。旧的万象语法模型只保留本地管理功能。Windows 安装器仅在用户勾选后下载组合。
- **隐私** 可选明文回放只记录末尾 30 个字符的上文。Windows 设置程序默认不启动点击与卡顿诊断，不生成进程转储。macOS 保留[系统 Caps Lock 切换](../macos/README.md#切换输入法)，单按 Shift 不切换中英文。

### 发布前验证

在 Windows 上运行完整设置测试，覆盖系统图像解码和画廊缩略图。运行 [Windows Client 工作流](../.github/workflows/windows-client.yml) 检查 x86 和 x64 候选窗绘制、断线回退和重连。打包后核对两端的版本号和校验文件。

| 平台 | 预期安装包文件名 | 签名状态 |
|---|---|---|
| Windows x64 | `suzu-windows-v3.3.0.1-x64.exe` | EXE 未签名 |
| macOS Apple Silicon | `suzu-macos-v3.3.0.1.pkg` | 应用使用 ad hoc 签名，PKG 未签名、未公证 |

macOS 的系统短版本号显示上游版本。要查看包含 Hardened 修订号的完整版本，请打开 Suzu 设置里的“关于”。

每个安装包附带同名 `.sha256` 文件。管理员可在发布页核对源码、相对上游的改动和构建记录。哈希值能检查文件完整性，无法单独证明发布者身份。

## 桌面版网络与外观权限

下列开关默认关闭。首次从上游版本或更名前的本地构建切换时，需重新授权互联网访问、在线画廊、未签名外观安装、主题 MCP 服务和蓝牙同步。原有配对记录不会自动开启监听。更改只适用于本机。Android 不受影响。

| 目的 | 操作 | 范围 |
|---|---|---|
| 允许访问互联网 | 在“高级与诊断”中打开“允许访问互联网” | 控制线路探测、应用更新、模型、词库和在线画廊发起的新请求。关闭前已发出的请求可能完成。主动打开的浏览器链接由浏览器处理。 |
| 探测线路 | 允许联网后，在“高级与诊断 → 网络线路”点击“探测线路” | 并发向 GitHub、Hugging Face、HF-Mirror、Cloudflare 和 EdgeOne 发送 HEAD 请求，不跟随重定向。只在内存中保留结果。启动和打开页面都不会触发五站探测。 |
| 记录设置程序性能日志（Windows） | 在“高级与诊断”打开“记录设置程序性能日志” | 在本机记录设置操作类型、耗时、结果、窗口内点击异常和界面卡顿，文件为 `%LOCALAPPDATA%\Suzu\logs\settings-diagnostics.log`。超过 512 KiB 后轮换为 `.old`，关闭开关后停止记录，已有文件会保留。 |
| 下载模型 | 在使用引导或“模型”页点击下载或继续下载 | 联网关闭时先询问。允许后保存全局联网设置，继续下载所选的单模型或组合。拒绝时不发起请求，联网保持关闭。已联网时不重复询问，使用本地文件无需授权。 |
| 更新白霜词库 | 允许联网后，进入“词库”，在白霜词库旁点击“检查更新” | 启动设置或打开词库页只读本机状态。查到新版本后，点击“更新”才下载并安装。 |
| 使用在线画廊 | 允许联网后，在“方寸画廊”开启“在线画廊” | 官方画廊支持镜像。自定义源和预览图限于同源 HTTPS。所有在线外观包均需通过大小和 SHA-256 校验。 |
| 导入未签名外观 | 在“方寸画廊”开启“允许安装未签名外观” | 同时适用于本地导入和在线安装。只在信任来源时开启，用完可关闭。签名无效仍拒绝安装。关闭不移除已经装好的外观。 |
| 使用蓝牙同步 | 在“同步与迁移”开启“蓝牙同步与发现” | 无需开启互联网访问。离开此页或关闭开关会停止广播、扫描和连接，保留配对记录。 |
| 使用主题设计工具 | 在“方寸绘境 → MCP”开启“启用 MCP 服务” | 允许已接入的客户端调用本地主题工具。关闭后会拒绝工具调用，保留客户端配置。 |

**候选映射按配对设备单独授权。** 在“同步与迁移”中选定设备，开启“同步候选映射”。新配对、旧配对和从上游切换的配对默认关闭此项。双方都支持并开启后才会交换映射，删除也会传播。解除配对会撤销该项授权。

映射保存在本机的 `emoji_custom.txt`，同步时保留本地注释。为防止旧设备恢复已删除的候选，`suzu_sync/mapping_state.tsv` 仍会保存删除过的映射及其版本，后续同步会向已授权的设备发送这些删除记录。关闭同步会停止交换数据，已保存的映射和同步记录仍保留。

Windows 不再为同步申请防火墙入站规则。安装或卸载时只清理指向本安装目录中 SuzuServer.exe 的旧同步规则。

Windows 切换输入焦点时不再记录目标程序名称和进程号。手动导出的本地诊断包会过滤旧版焦点、点击记录，排除输入事件流、用户词库和内存转储。包内仍包含部分设置和运行日志，请在分享前检查内容。

## 更新与下载来源

- 在“高级与诊断 → 网络线路”可选择优先使用 Hugging Face 或 HF-Mirror。自动模式下，如果尚未手动探测，下载模型时会先从各源取约 1 MB 测速。线路偏好保存在本机的 `network_routes.hardened.json` 中。
- 模型和词库在原下载源失败后才尝试备用镜像，默认先 Cloudflare（`download.suzu-ime.com`），再 EdgeOne（`mirror.suzu-ime.com`）。可手动指定优先镜像，自动模式会参考本次启动后的探测结果。客户端用预期的 SHA-256 构造 `/blob/<sha256>` 地址。权重、词表分别校验，大小或哈希不符的文件不会安装。取消下载后不再尝试下一条线路。
- 官方画廊优先使用 GitHub，失败时尝试两条镜像的 `/gallery/` 路径。镜像索引只能提供通过内置公钥验签的条目。外观包还要校验长度、SHA-256 和实际内容指纹。缺少独立校验值的预览图仅从原站读取。自定义画廊不切换到官方镜像。
- 上游镜像提供的是原版安装包。Hardened 客户端不会读取其发布清单，也不会用镜像给出的摘要替换本机模型名录或 Hardened 词库名录。
- 开启互联网访问后，可在“关于”手动检查应用更新。启用自动检查时，成功检查后至少间隔 24 小时再自动检查。只提示更高版本，同一版本的系统通知至少间隔 3 天。自动检查偏好沿用原版的设置，更新缓存保存在独立的 `update_state.hardened.json` 中。客户端只接受本仓库匹配标签、版本、文件名和下载地址的正式版，下载后校验 SHA-256。GitHub API 限流时，客户端从同一发布页获取标签和附件校验文件。
- 白霜词库更新读取 [Hardened 分支的名录](https://github.com/atYuguo/suzu-ime/blob/Hardened/dicts.json)，按需向 GitHub 查询提交时间。包文件来自 [rime-suzu 的 dict-packs](https://github.com/1zumiii/rime-suzu/releases/tag/dict-packs)。下载后核对名录中的长度和 SHA-256，再解压。维护者更新名录时应一起审查词库包。
- Windows 安装器默认不勾选模型。勾选只允许这一次下载，不改变日常联网偏好。手动导入本地模型时应自行确认来源。

## 首次推送 Hardened 分支

确认 `origin` 指向 `atYuguo/suzu-ime`。以下命令只推送分支并建立本地跟踪关系，不推送标签，也不会发布安装包。推送后，客户端才能读取 [Hardened 的在线词库名录](https://raw.githubusercontent.com/atYuguo/suzu-ime/Hardened/dicts.json)。

```sh
git remote get-url origin
git push --no-follow-tags -u origin Hardened
```

## 发布 Hardened 修订版

1. 在 [Actions](https://github.com/atYuguo/suzu-ime/actions) 确认已为此 fork 启用工作流，允许发布任务用 `GITHUB_TOKEN` 写入仓库内容。
2. 核对 fork 中的上游标签 `Suzu-ime-vX.Y.Z` 指向已审查、已合入 `Hardened` 的上游提交。工作流从发布版本的前三段查找该标签并验证提交历史。若 fork 缺少该标签，应先核对上游与本地标签指向同一提交，再单独推送该基线标签。不要覆盖已有标签。
3. 将 `macos/CMakeLists.txt` 和 `windows/Installer/version.txt` 设为相同的 `X.Y.Z.N` 后提交。同一上游基线的修订号 `N` 从 1 开始递增。以下以 `3.3.0.1` 为例，已创建标签时跳过 `git tag`。

   ```sh
   git diff --stat Suzu-ime-v3.3.0 Hardened
   git tag -a Hardened-v3.3.0.1 Hardened -m "Suzu IME Hardened v3.3.0.1"
   ```

4. 先推送分支，再核对远端分支顶端并单独推送该标签。新标签触发公开发布。

   ```sh
   git push --no-follow-tags origin Hardened &&
     git fetch --no-tags origin Hardened &&
     test "$(git rev-parse 'refs/tags/Hardened-v3.3.0.1^{commit}')" = "$(git rev-parse FETCH_HEAD)" &&
     git push --no-follow-tags origin refs/tags/Hardened-v3.3.0.1
   ```

5. 在 [Hardened desktop release](https://github.com/atYuguo/suzu-ime/actions/workflows/hardened-release.yml) 查看构建。完成前保持远端 `Hardened` 和标签指向同一提交。两端测试、打包和校验通过后，工作流创建一个包含四个附件的 Release 并标记为 Latest。请勿提前手动创建同名 Release。

临时网络错误可在 Actions 重跑失败的任务。发布阶段若留下草稿，先核对草稿及附件再处理。请勿覆盖已发布的标签或替换同版本安装包，客户端按版本号判断是否升级。
