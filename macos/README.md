# macOS

Suzu for macOS 是基于 macOS 原生输入法框架开发的独立输入法，内置 Rime 输入方案、本地推理核心及设置应用，无需安装鼠须管。源码结构见下方“目录结构”，输入核心见 [input-core/README.md](../input-core/README.md)。

## 安装

系统要求：Apple 芯片，macOS 15 及以上。

从 [NV-Hardened 发布列表](https://github.com/atYuguo/suzu-ime/releases?q=NV-Hardened-v) 选择带 macOS 安装包的正式版本。例如，`NV-Hardened-v4.2.0.2` 对应 `suzu-macos-v4.2.0.2.pkg`。Windows 与 macOS 可分别发布，同一版本可能暂时只有一种安装包。安装前请核对同名 `.pkg.sha256`。

安装时可以选位置：“仅为我安装”装到 `~/Library/Input Methods`，不需要管理员密码；“为所有用户安装”装到 `/Library/Input Methods`，需要管理员授权。位置在首次安装时选定，之后升级请选同一个位置。安装包还会在“应用程序”里放一个“Suzu 设置”（`/Applications` 不可写时放在 `~/Applications`），没有输入框聚焦时也能从 Spotlight 或启动台打开设置。首次安装结束后会打开 Suzu 设置的使用引导，依次完成三步：

1. 在系统设置里添加 Suzu。macOS 不允许安装包直接添加第三方输入法。添加后引导会自动切换到 Suzu。
2. 授予辅助功能权限。可以跳过。
3. 选择推理模式并下载模型。默认是汇流，也可以换成交织或原初。可以跳过，之后在设置的“模型与推理”页下载。

在 Suzu 设置里更新时，“仅为我安装”的 Suzu 会直接装回原位置，不用再选；“为所有用户安装”的会打开安装器。

升级时保留当前使用的输入法。新版本有功能要介绍时，升级后会打开一次设置并弹出介绍，每次介绍只出现一次。

## 从源码构建

在仓库根目录执行：

```bash
cmake -G Ninja -S macos -B tmp/build-macos
cmake --build tmp/build-macos
ctest --test-dir tmp/build-macos          # 前端与设置应用的自检
macos/scripts/install_dev.sh              # 签名后装到 ~/Library/Input Methods，并切换一次输入源
```

`install_dev.sh` 优先使用本机的“Suzu Local Dev Signing”证书签名。签名身份不变，辅助功能授权在重装后仍然有效。打安装包用 `macos/scripts/package_release.sh --local`，产物在 `tmp/release-macos`。

### NV-Hardened 发布构建

在安装完整 Xcode 26 或以上、CMake、Ninja 和 Rust 的 macOS 构建机上，运行 `VERSION=4.2.0.2 bash macos/scripts/build_nv_release.sh`。脚本取固定的方案与语音依赖并校验词库，输出只含顶层 `Suzu.app` 的 `tmp/Suzu.tar`。Apple 芯片机器直接运行测试。Intel 机器交叉编译 ARM64 发布包，在单独的 x86_64 构建目录运行本机测试，发布产物仍只支持 Apple 芯片。

签名任务在隔离的 GitHub 托管机上将归档解到 `tmp/build-macos`，使用 `macos-release` 环境运行 `bash macos/scripts/package_ci.sh`。应用、动态库、辅助程序和密码保管 XPC 服务都使用 Hardened 的同一固定应用证书。签名任务逐一核对指纹，任一不符即停止。安装包和摘要输出到 `tmp/release-macos`。该证书用于应用代码，安装器本身没有 Apple Developer ID Installer 签名或 Apple 公证。

应用使用 `SuzuReleaseVersion` 记录四段版本。`4.2.0.2` 的系统短版本号为 `4.2.0`，构建号为 `4.2.2`。应用只识别本仓库 `NV-Hardened-vX.Y.Z.N` 正式标签下文件名、下载地址、大小和 SHA-256 均匹配的 macOS 包。更新缓存与 Hardened 独立。

## 目录结构

| 路径 | 内容 |
|---|---|
| `CMakeLists.txt` | 顶层工程，构建 Suzu.app、内嵌的 SuzuSettings.app 和前端检查 |
| `Shell/` | 输入法主程序 Suzu.app 的外壳：登记输入法、转发 IMK 回调、更换前端。`SuzuFrontendAPI.h` 是它与前端的全部约定 |
| `SuzuInput/` | 输入法前端，编成动态库。`Sources/App` 是入口、换新和辅助功能状态上报，`Sources/Core` 是 C ABI 的 Swift 封装，`Sources/Input` 是输入会话、键码转换、行内组字和宿主上文读取，`Sources/UI` 是候选窗 |
| `SuzuSettings/` | 设置应用。`Sources/App` 是入口和无窗口自检，`Sources/Bridge` 封装 `suzu_settings_*`，`Sources/Settings` 是各设置页，`Sources/Models`、`Sources/Migration`、`Sources/Setup` 分别是模型管理、鼠须管迁移和首次使用引导 |
| `SettingsLauncher/` | 放进“应用程序”的设置启动器，打开 Suzu.app 里的设置应用，并处理 `suzu://settings`、`suzu://setup` 链接 |
| `Shared/` | 两个应用共用的源码（外观设置、桥接头文件）和资源（图标、签名权限） |
| `Tests/` | 无窗口的前端检查 |
| `scripts/` | 开发安装、打包、组装内置方案、生成图标、提取设置文案 |

## 用户数据

用户数据保存在 `~/Library/Application Support/Suzu`，包括用户词库、输入习惯、模型和语法模型，与鼠须管的 `~/Library/Rime` 相互独立。

## 升级

升级时输入法进程通常不退出，在进程内换上新版，已打开的应用不用重开。

- 主程序 `Suzu` 只是外壳（`Shell/`）：向系统登记输入法，把按键等回调转给前端。前端 `SuzuFrontend_<标识>.dylib` 和输入核心都可以在进程内更换。
- 安装包的 postinstall 先为新版建好词库索引，再通知正在运行的进程。进程等组字结束后换上新版，新版启动失败时退回旧版。
- 核心和内置方案从 `~/Library/Application Support/Suzu/runtime/<版本>/` 加载。这个目录是应用包的 APFS 克隆，安装器改应用包时不影响正在运行的版本。
- 核心只依赖系统库（构建时由 `scripts/stamp_build_identity.sh` 核对）。前端的文件名、模块名和 C 类型名都带标识（见 `cmake_frontend_identity.cmake`），新旧两版在同一进程里互不影响。前端里不要用 `@objc(名字)` 写死类名。
- 以下情况改为结束进程，系统在下次使用时启动新版：
  - 外壳有改动，或从没有外壳的旧版升级。
  - 只换核心时，前端与核心或方案数据的约定有不兼容的改动。这时把 `CMakeLists.txt` 里的 `SUZU_FRONTEND_ABI` 加 1。
  - 同一进程已换过 8 次。旧的前端和核心无法卸载，换的次数有上限。
- 结束过进程后，微信等个别一直开着的应用不会连上新进程，需要重新打开。更新完成后，设置的“关于”页会给出提示。

## 设置

| 页面 | 功能 |
|---|---|
| 方寸绘境 | 编辑候选框的版式、配色、材质、描边和场景 |
| 方寸画廊 | 下载、套用和管理外观主题 |
| 输入功能 | 设置拼写方案、候选和各项输入辅助功能 |
| 快捷键与工具 | 修改快捷键，开关日期、计算器等输入工具 |
| AI 与排序 | 调整候选排序和生成参数，默认锁定，解锁后才能修改 |
| 模型与推理 | 选择推理模式，下载及管理 AI 排序模型 |
| 个人词汇系统 | 管理自动学习的动态词汇和自定义候选映射 |
| 造词工坊 | 用公式定义构词规则 |
| 词库 | 启用附加词库，导入自己的词库 |
| 同步与迁移 | 通过蓝牙或 WebDAV 与其他设备同步，从鼠须管导入数据 |
| 高级与诊断 | 管理联网和同步权限，查看运行状态，备份设置和用户数据，重建索引，选择下载线路 |
| 关于 | 查看版本、检查更新和反馈问题 |

## 联网与隐私

“高级与诊断”中的外网访问、蓝牙设备同步、WebDAV 同步分别授权，默认全部关闭。权限只保存在本机的 `~/Library/Application Support/Suzu-Hardened/network-access.json`，不随设置备份、迁移或同步开启。关闭外网仍可单独开启任一同步方式。开启相应权限后，原有配对、服务器和自动同步配置会重新生效。

- 外网访问允许应用通过 HTTPS 发起 GET 和 HEAD 请求来检查更新、探测线路、下载资源，也允许打开外部链接。打开的网页由系统浏览器处理。应用更新只查 GitHub 上的 `atYuguo/suzu-ime`，从该仓库的发布资产和 GitHub 分发服务下载，安装前校验文件大小和 SHA-256。
- 外网关闭时，初次设置和手动安装模型会单独提示联网范围。确认后只授权本次模型下载，完成、取消或失败后失效。可跳过下载继续使用输入法。
- 蓝牙和 WebDAV 使用原生加密同步。WebDAV 只接受 HTTPS，拒绝重定向，连接测试仅列目录。WebDAV 服务器会收到登录验证信息和同步请求。蓝牙不传递 WebDAV 密码或同步码。设置应用不提供剪贴板操作，请手动输入同步码。
- “高级与诊断”中的用户数据备份写入本机的默认目录。关闭“个人词汇系统 → 自动学习”后，基础用户词库停止学习拼音和词频，动态短语也停止学习。最近使用优先、个人词对和纠错记忆由各自的开关控制。清空动态词汇只会删除动态词汇，不会清除基础用户词库。

## 辅助功能权限

AI 读取光标前的文字作为上文时，需要在“系统设置 → 隐私与安全性 → 辅助功能”中为 Suzu 授权，也可以在首次使用引导里完成授权。未授权时仍可正常输入，AI 使用已上屏的文字作为上文。

## AI 重排

候选由 input-core 的原生管线排序，三个平台共用 `core/logic` 的同一份实现：

- 开关：方案开关 `ai_rerank`，默认开启。关闭时不发模型请求，候选按 Rime 原顺序。
- 范围：只取前 `scan_limit`（默认 80）个候选重排，其余按原顺序接在后面。默认对 2 个字母及以上的输入触发（`code_pattern: [a-z]{2,}`），单个字母不重排，避开置顶词（`d`→的）。
- 上文：优先用前台应用里光标前的文字，读不到时用已上屏的文字。读到路径、代码符号、终端框线或连续 10 个以上的英文数字就截断，截完不足 2 个字也改用已上屏的文字。密码框不读。读到的文字只在内存里，不写文件、不记日志。
- 辅助功能最多读取光标前 160 个 UTF-16 代码单元。失焦、锁屏、睡眠或切换到安全输入时清理上下文。约 29 秒没有输入活动时清理前文快照并暂停读取文字，直至再次输入。正在组字的候选仍可继续使用。
- 本版关闭输入诊断日志。升级不会自动删除旧版已有的日志或学习记录。
