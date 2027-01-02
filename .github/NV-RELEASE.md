## NV-Hardened 桌面版

本版基于 Suzu IME 4.2.0。普通联网、蓝牙和 WebDAV 默认关闭，可分别开启。首次设置时可单次允许模型下载。输入上下文仅供本机短时使用，移除了剪贴板访问，WebDAV 同步强制端到端加密。

首次切换到 NV-Hardened 请手动安装，建议先备份现有用户数据。两条发布通道使用相同的应用标识和数据目录，请选用其中一个版本。NV-Hardened 客户端只检查本通道的更新。

- **Windows x64** 请下载以 `-x64.exe` 结尾的安装包。Windows 安装包没有 Authenticode 签名。
- **macOS Apple Silicon** 请下载 `.pkg`。应用及内嵌代码使用 Hardened 的固定自签证书，外层安装包没有 Apple Installer 签名或公证。
- Windows 和 macOS 分别构建和发布。请按平台核对附件与同名 `.sha256` 文件。某个平台的附件暂缺时，请等待该平台的构建完成。

[隐私设置与升级说明](https://github.com/atYuguo/suzu-ime/blob/NV-Hardened/docs/NV-Hardened.md)
