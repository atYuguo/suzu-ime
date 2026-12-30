# Hardened 桌面版发布与更新

## 安装和切换

从 [atYuguo/suzu-ime 的 Releases](https://github.com/atYuguo/suzu-ime/releases) 选择 `Hardened-vX.Y.Z.N` 正式版。前三段沿用上游版本，第四段是 Hardened 修订号。从上游切换或从 Hardened v2.1.0 升级时，请手动安装对应平台的安装包并重启输入法及设置程序。新版客户端可以识别后续四段版本。

## Hardened v2.3.0.5

Windows 新增[中文优先](../windows/README.md#中文优先)，与 macOS 共用同一套 [QA5 排序参数](ai-wanxiang.md)。在“设置 → 模型 → 推荐方案”中主动开启后，输入法会复用或下载 PG100 和万象 LTS，校验通过后自动重新部署。方案会关闭误触纠错，适合拼音通常按对的用户。

“输入功能”和“AI 与排序”会显示方案接管的值。关闭中文优先即可恢复原模型和参数，已下载的文件保留。macOS 沿用 [v2.3.0.4](https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v2.3.0.4) 的签名身份。

## Hardened v2.3.0.4

沿用 v2.3.0.1 的上游基线。v2.3.0.2 和 v2.3.0.3 仅有构建标签，未发布安装包。与[上一版](https://github.com/atYuguo/suzu-ime/releases/tag/Hardened-v2.3.0.1)相比，本次修订包含以下变化。

- **macOS 安装和授权** 输入法及内置组件改用固定自签证书，便于后续升级保留辅助功能授权。从临时签名版升级后请重启输入法，首次切换可能需要[重新授权](../macos/README.md#安装)。安装时会识别从其他目录启动的同一输入法，避免旧副本继续占用输入连接。
- **输入排序** 优先保留读音匹配的候选。每次输入跨页合计默认最多显示 2 条模糊音词组或句子，单字和置顶词不计入。可在“候选显示”中调整上限，设为 0 时不限数量。
- **macOS 推理** 在“模型与推理”中可一键启用[中文优先](../macos/README.md#中文优先)并恢复原设置。有关评测和复现方法，见 [AI 与万象配置评测](ai-wanxiang.md)。

## Hardened v2.3.0.1

桌面版以 [Suzu IME v2.3.0](https://github.com/1zumiii/suzu-ime/releases/tag/Suzu-ime-v2.3.0) 的提交 [`22c6934`](https://github.com/1zumiii/suzu-ime/commit/22c6934d6890f1890fc3f4c0a5c7e72b09a1f805) 为基线，包含上游从 v2.2.0 到该标签的 57 个提交。标签之后的 `main` 改动不在本次范围内。上一版见 [Hardened v2.2.0.1](https://github.com/atYuguo/suzu-ime/blob/Hardened-v2.2.0.1/docs/hardened-release.md)。

- **输入与排序** 覆盖全部输入的整句候选默认最多显示 2 条，已有用户也会应用新默认值。将 `llm_rerank/sentence_keep` 设为 0 可恢复不限条数。新增 `emoji_defer_filter/max_count` 限制去重后的表情候选数量，默认 0 不限，自定义映射不占名额。
- **候选窗** 双拼可显示实际按键字母，拼音注释和 AI 标志可以分别隐藏。Windows 可单独控制编码显示，改由 SuzuServer 绘制候选窗并复用已解码的外观资源。输入法前端负责定位和显示，失去连接时回退到本地绘制。
- **设置与更新** “关于”页集中显示版本、更新和项目链接。两端保留 Hardened 发布源与安装包校验，不载入更新说明中的远程图片。新增的五站线路探测需要手动触发，选择备用镜像只影响资源下载顺序。
- **同步** 连接多地址设备时优先尝试可用地址。连接、握手或身份校验失败时可尝试下一个地址，确认对方是已配对设备后才交换数据，已开始的同步不会重放。保留局域网同步和按设备授权的候选映射开关，关闭同步会中断正在进行的连接。
- **隐私与按键** Windows 设置程序的性能日志默认关闭，不生成进程转储。桌面版的可选明文回放仍只保留末尾 30 个字符的上文。macOS 保留[系统 Caps Lock 切换](../macos/README.md#切换输入法)，单按 Shift 不切换中英文。

Android 源码与上游标签一致，包含九键拼音切换、分段选词、模糊音显示和更新说明图片处理等修复。Hardened 发布流程只构建桌面版。

## 发布前验证

在 Windows 上运行完整设置测试，覆盖系统图像解码和画廊缩略图。运行 [Windows Client 工作流](../.github/workflows/windows-client.yml) 检查 x86 和 x64 候选窗绘制、断线回退和重连。打包后核对两端的版本号和校验文件。

| 平台 | 预期安装包文件名 | 签名状态 |
|---|---|---|
| Windows x64 | `suzu-windows-v2.3.0.5-x64.exe` | EXE 未签名 |
| macOS Apple Silicon | `suzu-macos-v2.3.0.5.pkg` | 应用使用固定自签证书，PKG 未签名、未公证 |

macOS 的系统短版本号显示上游版本。要查看包含 Hardened 修订号的完整版本，请打开 Suzu 设置里的“关于”。

每个安装包附带同名 `.sha256` 文件。管理员可在发布页核对源码、相对上游的改动和构建记录。哈希值能检查文件完整性，无法单独证明发布者身份。

## 桌面版网络与外观权限

下列开关默认关闭。首次从上游版本或更名前的本地构建切换时，需重新授权互联网访问、在线画廊、未签名外观安装和局域网同步。原有配对记录不会自动开启监听。更改只适用于本机。Android 不受影响。

| 目的 | 操作 | 范围 |
|---|---|---|
| 允许访问互联网 | 在“状态与诊断”中打开“允许访问互联网” | 控制线路探测、应用更新、模型、词库和在线画廊发起的新请求。关闭前已发出的请求可能完成。主动打开的浏览器链接由浏览器处理。 |
| 探测线路 | 允许联网后，在“状态与诊断 → 网络线路”点击“探测线路” | 并发向 GitHub、Hugging Face、HF-Mirror、Cloudflare 和 EdgeOne 发送 HEAD 请求，不跟随重定向。只在内存中保留结果。启动和打开页面都不会触发五站探测。 |
| 记录设置程序性能日志（Windows） | 在“状态与诊断”打开“记录设置程序性能日志” | 在本机记录设置操作类型、耗时、结果和界面卡顿，文件为 `%LOCALAPPDATA%\Suzu\logs\settings-diagnostics.log`。超过 512 KiB 后轮换为 `.old`，关闭开关后停止记录，已有文件会保留。 |
| 下载模型 | 在使用引导或“模型”页点击下载或继续下载 | 联网关闭时先询问。允许后保存全局联网设置，继续下载所选的单模型、组合或语法模型。拒绝时不发起请求，联网保持关闭。已联网时不重复询问，使用本地文件无需授权。 |
| 更新白霜词库 | 允许联网后，进入“词库”，在白霜词库旁点击“检查更新” | 启动设置或打开词库页只读本机状态。查到新版本后，点击“更新”才下载并安装。 |
| 使用在线画廊 | 允许联网后，在“方寸画廊”开启“在线画廊” | 官方画廊支持镜像。自定义源和预览图限于同源 HTTPS。所有在线外观包均需通过大小和 SHA-256 校验。 |
| 导入未签名外观 | 在“方寸画廊”开启“允许安装未签名外观” | 同时适用于本地导入和在线安装。只在信任来源时开启，用完可关闭。签名无效仍拒绝安装。关闭不移除已经装好的外观。 |
| 在局域网同步 | 在“同步与迁移”中开启“局域网同步” | 无需开启互联网访问。配对新设备时另行开启“发现附近的设备”，用本地 DNS-SD 查找对方。关闭同步会停止监听与发现，保留配对记录。 |

**候选映射按配对设备单独授权。** 在“同步与迁移”中选定设备，开启“同步候选映射”。新配对、旧配对和从上游切换的配对默认关闭此项。双方都支持并开启后才会交换映射，删除也会传播。解除配对会撤销该项授权。

映射保存在本机的 `emoji_custom.txt`，同步时保留本地注释。为防止旧设备恢复已删除的候选，`suzu_sync/mapping_state.tsv` 仍会保存删除过的映射及其版本，后续同步会向已授权的设备发送这些删除记录。关闭同步会停止交换数据，已保存的映射和同步记录仍保留。

Windows 安装时不添加入站规则，升级时尝试清理相同安装路径下旧版的宽泛规则。开启同步时由系统请求管理员授权，仅为安装目录中的 `SuzuServer.exe` 放行专用网络和域网络上本地子网的 TCP 47321 入站连接。拒绝授权就不开启同步。关闭时先停止监听，再申请移除规则。若取消移除，可在同一页重试。卸载时也会清理规则。

## 更新与下载来源

- 在“状态与诊断 → 网络线路”可选择优先使用 Hugging Face 或 HF-Mirror。自动模式下，如果尚未手动探测，下载模型时会先从各源取约 1 MB 测速。线路偏好保存在本机的 `network_routes.hardened.json` 中。
- 模型和词库在原下载源失败后才尝试备用镜像，默认先 Cloudflare（`download.suzu-ime.com`），再 EdgeOne（`mirror.suzu-ime.com`）。可手动指定优先镜像，自动模式会参考本次启动后的探测结果。客户端用预期的 SHA-256 构造 `/blob/<sha256>` 地址。权重、词表分别校验，大小或哈希不符的文件不会安装。取消下载后不再尝试下一条线路。
- 官方画廊优先使用 GitHub，失败时尝试两条镜像的 `/gallery/` 路径。镜像索引只能提供通过内置公钥验签的条目。外观包还要校验长度、SHA-256 和实际内容指纹。缺少独立校验值的预览图仅从原站读取。自定义画廊不切换到官方镜像。
- 上游镜像提供的是原版安装包。Hardened 客户端不会读取其发布清单，也不会用镜像给出的摘要替换本机模型名录、万象固定校验值或 Hardened 词库名录。
- 开启互联网访问后，可在“关于”手动检查应用更新。启用自动检查时，成功检查后至少间隔 24 小时再自动检查。只提示更高版本，同一版本的系统通知至少间隔 3 天。自动检查偏好沿用原版的设置，更新缓存保存在独立的 `update_state.hardened.json` 中。客户端只接受本仓库匹配标签、版本、文件名和下载地址的正式版，下载后校验 SHA-256。GitHub API 限流时，客户端从同一发布页获取标签和附件校验文件。
- 白霜词库更新读取 [Hardened 分支的名录](https://github.com/atYuguo/suzu-ime/blob/Hardened/dicts.json)，按需向 GitHub 查询提交时间。包文件来自 [rime-suzu 的 dict-packs](https://github.com/1zumiii/rime-suzu/releases/tag/dict-packs)。下载后核对名录中的长度和 SHA-256，再解压。维护者更新名录时应一起审查词库包。
- Windows 安装器默认不勾选模型。勾选只允许这一次下载，不改变日常联网偏好。两端对在线下载的[万象 LTS](https://github.com/amzxyz/rime-wanxiang-data/releases/tag/LTS) 固定了附件 `875041727` 的长度和 SHA-256。若上游替换同名文件，会拒绝安装，需在复核后同时更新两端的校验值。用户手动导入本地模型时应自行确认来源。

## 首次推送 Hardened 分支

确认 `origin` 指向 `atYuguo/suzu-ime`。以下命令只推送分支并建立本地跟踪关系，不推送标签，也不会发布安装包。推送后，客户端才能读取 [Hardened 的在线词库名录](https://raw.githubusercontent.com/atYuguo/suzu-ime/Hardened/dicts.json)。

```sh
git remote get-url origin
git push --no-follow-tags -u origin Hardened
```

## macOS 发布签名

在仓库的 `macos-release` 环境中，仅允许受信任的 `Hardened-v*` 标签部署。将同一份含私钥的 .p12 的 Base64 和导出密码分别存入环境机密 `MACOS_P12_BASE64`、`MACOS_P12_PASSWORD`，把证书的 40 位 SHA-1 指纹存入环境变量 `MACOS_SIGN_SHA1`。离线备份证书和密码，不要提交到仓库或每次构建重新生成。

发布时，同一台 Apple Silicon 运行器负责编译应用、测试前端、共享核心和 SuzuProtocol。首次运行使用 `xcode-27`，在 Actions 重跑失败任务时，第二次使用 `macos-15` 和 Xcode 26.3，第三次及以后使用 `macos-26`。单独运行 Windows Client 仍会执行 Mac 端协议和共享核心测试。

构建和测试通过后，独立的 `macos-26-intel` 任务在临时钥匙串中导入证书，签署并核验主程序和内置组件。打包时不会运行输入法，安装包仍仅支持 Apple Silicon。缺少配置或证书不匹配时，两端都不会发布。可用 `codesign -dr- "$HOME/Library/Input Methods/Suzu.app"` 查看安装后的身份规则，核对应用标识和证书指纹。自签名不能提供 Apple 的开发者身份认证。

## 发布 Hardened 修订版

1. 在 [Actions](https://github.com/atYuguo/suzu-ime/actions) 确认已为此 fork 启用工作流，允许发布任务用 `GITHUB_TOKEN` 写入仓库内容。
2. 核对 fork 中的上游标签 `Suzu-ime-vX.Y.Z` 指向已审查、已合入 `Hardened` 的上游提交。工作流从发布版本的前三段查找该标签并验证提交历史。若 fork 缺少该标签，应先核对上游与本地标签指向同一提交，再单独推送该基线标签。不要覆盖已有标签。
3. 将 `macos/CMakeLists.txt` 和 `windows/Installer/version.txt` 设为相同的 `X.Y.Z.N` 后提交。同一上游基线的修订号 `N` 从 1 开始递增。以下以 `2.3.0.5` 为例，已创建标签时跳过 `git tag`。

   ```sh
   git diff --stat Suzu-ime-v2.3.0 Hardened
   git tag -a Hardened-v2.3.0.5 Hardened -m "Suzu IME Hardened v2.3.0.5"
   ```

4. 先推送分支，再核对远端分支顶端并单独推送该标签。新标签触发公开发布。

   ```sh
   git push --no-follow-tags origin Hardened &&
     git fetch --no-tags origin Hardened &&
     test "$(git rev-parse 'refs/tags/Hardened-v2.3.0.5^{commit}')" = "$(git rev-parse FETCH_HEAD)" &&
     git push --no-follow-tags origin refs/tags/Hardened-v2.3.0.5
   ```

5. 在 [Hardened desktop release](https://github.com/atYuguo/suzu-ime/actions/workflows/hardened-release.yml) 查看构建。完成前保持远端 `Hardened` 和标签指向同一提交。两端测试、打包和校验通过后，工作流创建一个包含四个附件的 Release 并标记为 Latest。请勿提前手动创建同名 Release。

临时网络错误可在 Actions 重跑失败的任务。发布阶段若留下草稿，先核对草稿及附件再处理。请勿覆盖已发布的标签或替换同版本安装包，客户端按版本号判断是否升级。
