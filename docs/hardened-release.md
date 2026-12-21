# Hardened 桌面版发布与更新

## 安装和切换

从 [atYuguo/suzu-ime 的 Releases](https://github.com/atYuguo/suzu-ime/releases) 选择 `Hardened-vX.Y.Z.N` 正式版。前三段沿用上游版本，第四段是 Hardened 修订号。从上游切换或从 Hardened v2.1.0 升级时，请手动安装对应平台的安装包并重启输入法及设置程序。新版客户端可以识别后续四段版本。

## Hardened v2.2.0.1

本次合并以 [Suzu IME v2.2.0](https://github.com/1zumiii/suzu-ime/releases/tag/Suzu-ime-v2.2.0) 的提交 [`b02bcdd`](https://github.com/1zumiii/suzu-ime/commit/b02bcddd63394406a571789f1ce566c65a4fb20e) 为基线。前三段对应上游版本，最后一段表示首次 Hardened 修订。

- **输入与排序** 模型上文窗口由 30 字扩至最多约 96 字。分段选词后，排序和预解码都会考虑已选定但尚未上屏的文字。统一排序加入 Rime 候选质量分。
- **同步** 新增候选映射双向合并。macOS 会提示重新读取已变化的列表，Windows 保存单条修改时会保留同步进来的其他候选。具体授权和删除行为见下方说明。
- **外观** 新用户首次打开设置时，客户端从本地安装“奶油画室”。安装前校验包大小、SHA-256 和官方签名，即使用户允许导入未签名外观也不放宽校验。已有外观会保留。Windows 改进挂件缩放和 ClearType 显示，构建时校验内置字体的 SHA-256，字体只供应用使用。
- **下载** 桌面版保留本仓库的发布渠道和词库名录，模型、词库与官方画廊支持 Cloudflare 和 EdgeOne 备用下载。设置和使用引导在下载模型前按需请求联网授权。Windows 更新说明会清理 HTML 标签，图片仅显示说明文字，打开缓存也不会加载远程图片。
- **隐私** 推理窗口扩大后，桌面版可选的明文回放仍只保留末尾 30 个字符。macOS 不新增记录应用标识和按键事件的上屏诊断文件。输入事件流和训练语料仍默认关闭。
- **快捷键** macOS 保留[系统 Caps Lock 切换](../macos/README.md#切换输入法)。短按切换输入法，长按锁定大写，单按 Shift 不切换中英文。Windows 的快捷键保持不变。

Android 源码同步上游的九键拼音、输入引导和下载镜像等更新。Hardened 的发布流程只构建桌面版。

| 平台 | v2.2.0.1 安装包 | 签名状态 |
|---|---|---|
| Windows x64 | `suzu-windows-v2.2.0.1-x64.exe` | EXE 未签名 |
| macOS Apple Silicon | `suzu-macos-v2.2.0.1.pkg` | 应用使用 ad hoc 签名，PKG 未签名、未公证 |

macOS 的系统短版本号显示上游版本。要查看包含 Hardened 修订号的完整版本，请打开 Suzu 设置里的“状态与诊断”。

每个安装包附带同名 `.sha256` 文件。管理员可在发布页核对源码、相对上游的改动和构建记录。哈希值能检查文件完整性，无法单独证明发布者身份。

## 桌面版网络与外观权限

下列开关默认关闭。首次从上游版本或更名前的本地构建切换时，需重新授权互联网访问、在线画廊、未签名外观安装和局域网同步。原有配对记录不会自动开启监听。更改只适用于本机。Android 不受影响。

| 目的 | 操作 | 范围 |
|---|---|---|
| 允许访问互联网 | 在“状态与诊断”中打开“允许访问互联网” | 控制应用更新、模型、词库和在线画廊发起的新请求。关闭前已发出的请求可能完成。主动打开的浏览器链接由浏览器处理。 |
| 下载模型 | 在使用引导或“模型”页点击下载或继续下载 | 联网关闭时先询问。允许后保存全局联网设置，继续下载所选的单模型、组合或语法模型。拒绝时不发起请求，联网保持关闭。已联网时不重复询问，使用本地文件无需授权。 |
| 更新白霜词库 | 允许联网后，进入“词库”，在白霜词库旁点击“检查更新” | 启动设置或打开词库页只读本机状态。查到新版本后，点击“更新”才下载并安装。 |
| 使用在线画廊 | 允许联网后，在“方寸画廊”开启“在线画廊” | 官方画廊支持镜像。自定义源和预览图限于同源 HTTPS。所有在线外观包均需通过大小和 SHA-256 校验。 |
| 导入未签名外观 | 在“方寸画廊”开启“允许安装未签名外观” | 同时适用于本地导入和在线安装。只在信任来源时开启，用完可关闭。签名无效仍拒绝安装。关闭不移除已经装好的外观。 |
| 在局域网同步 | 在“同步与迁移”中开启“局域网同步” | 无需开启互联网访问。配对新设备时另行开启“发现附近的设备”，用本地 DNS-SD 查找对方。关闭同步会停止监听与发现，保留配对记录。 |

**候选映射按配对设备单独授权。** 在“同步与迁移”中选定设备，开启“同步候选映射”。新配对、旧配对和从上游切换的配对默认关闭此项。双方都支持并开启后才会交换映射，删除也会传播。解除配对会撤销该项授权。

映射保存在本机的 `emoji_custom.txt`，同步时保留本地注释。为防止旧设备恢复已删除的候选，`suzu_sync/mapping_state.tsv` 仍会保存删除过的映射及其版本，后续同步会向已授权的设备发送这些删除记录。关闭同步会停止交换数据，已保存的映射和同步记录仍保留。

Windows 安装时不添加入站规则，升级时尝试清理相同安装路径下旧版的宽泛规则。开启同步时由系统请求管理员授权，仅为安装目录中的 `SuzuServer.exe` 放行专用网络和域网络上本地子网的 TCP 47321 入站连接。拒绝授权就不开启同步。关闭时先停止监听，再申请移除规则。若取消移除，可在同一页重试。卸载时也会清理规则。

## 更新与下载来源

- 模型和词库在原下载源失败后，依次尝试 Cloudflare（`download.suzu-ime.com`）和 EdgeOne（`mirror.suzu-ime.com`）。客户端用预期的 SHA-256 构造 `/blob/<sha256>` 地址。权重、词表分别校验，大小或哈希不符的文件不会安装。取消下载后不再尝试下一条线路。
- 官方画廊优先使用 GitHub，失败时尝试两条镜像的 `/gallery/` 路径。镜像索引只能提供通过内置公钥验签的条目。外观包还要校验长度、SHA-256 和实际内容指纹。缺少独立校验值的预览图仅从原站读取。自定义画廊不切换到官方镜像。
- 上游镜像提供的是原版安装包。Hardened 客户端不会读取其发布清单，也不会用镜像给出的摘要替换本机模型名录、万象固定校验值或 Hardened 词库名录。
- 开启互联网访问后，可在“状态与诊断”手动检查应用更新。若启用了自动检查，客户端每天最多检查一次，只提示更高版本。自动检查偏好沿用原版的设置，更新缓存保存在独立的 `update_state.hardened.json` 中。客户端只接受本仓库匹配标签、版本、文件名和下载地址的正式版，下载后校验 SHA-256。GitHub API 限流时，客户端从同一发布页获取标签和附件校验文件。
- 白霜词库更新读取 [Hardened 分支的名录](https://github.com/atYuguo/suzu-ime/blob/Hardened/dicts.json)，按需向 GitHub 查询提交时间。包文件来自 [rime-suzu 的 dict-packs](https://github.com/1zumiii/rime-suzu/releases/tag/dict-packs)。下载后核对名录中的长度和 SHA-256，再解压。维护者更新名录时应一起审查词库包。
- Windows 安装器默认不勾选模型。勾选只允许这一次下载，不改变日常联网偏好。两端对在线下载的[万象 LTS](https://github.com/amzxyz/rime-wanxiang-data/releases/tag/LTS) 固定了附件 `875041727` 的长度和 SHA-256。若上游替换同名文件，会拒绝安装，需在复核后同时更新两端的校验值。用户手动导入本地模型时应自行确认来源。

## 首次推送 Hardened 分支

确认 `origin` 指向 `atYuguo/suzu-ime`。以下命令只推送分支并建立本地跟踪关系，不推送标签，也不会发布安装包。推送后，客户端才能读取 [Hardened 的在线词库名录](https://raw.githubusercontent.com/atYuguo/suzu-ime/Hardened/dicts.json)。

```sh
git remote get-url origin
git push --no-follow-tags -u origin Hardened
```

## 发布 Hardened 修订版

1. 在 [Actions](https://github.com/atYuguo/suzu-ime/actions) 确认已为此 fork 启用工作流，允许发布任务用 `GITHUB_TOKEN` 写入仓库内容。
2. 核对 fork 中的上游标签 `Suzu-ime-vX.Y.Z` 指向已审查、已合入 `Hardened` 的上游提交。工作流从发布版本的前三段查找该标签并验证提交历史。若 fork 缺少该标签，应先核对上游与本地标签指向同一提交，再单独推送该基线标签。不要覆盖已有标签。
3. 将 `macos/CMakeLists.txt` 和 `windows/Installer/version.txt` 设为相同的 `X.Y.Z.N` 后提交。同一上游基线的修订号 `N` 从 1 开始递增。以下以 `2.2.0.1` 为例，已创建标签时跳过 `git tag`。

   ```sh
   git diff --stat Suzu-ime-v2.2.0 Hardened
   git tag -a Hardened-v2.2.0.1 Hardened -m "Suzu IME Hardened v2.2.0.1"
   ```

4. 先推送分支，再核对远端分支顶端并单独推送该标签。新标签触发公开发布。

   ```sh
   git push --no-follow-tags origin Hardened &&
     git fetch --no-tags origin Hardened &&
     test "$(git rev-parse 'refs/tags/Hardened-v2.2.0.1^{commit}')" = "$(git rev-parse FETCH_HEAD)" &&
     git push --no-follow-tags origin refs/tags/Hardened-v2.2.0.1
   ```

5. 在 [Hardened desktop release](https://github.com/atYuguo/suzu-ime/actions/workflows/hardened-release.yml) 查看构建。完成前保持远端 `Hardened` 和标签指向同一提交。两端测试、打包和校验通过后，工作流创建一个包含四个附件的 Release 并标记为 Latest。请勿提前手动创建同名 Release。

临时网络错误可在 Actions 重跑失败的任务。发布阶段若留下草稿，先核对草稿及附件再处理。请勿覆盖已发布的标签或替换同版本安装包，客户端按版本号判断是否升级。
