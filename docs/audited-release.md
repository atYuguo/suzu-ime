# Audited 桌面版发布与更新

## 安装和切换

从 [atYuguo/suzu-ime 的 Releases](https://github.com/atYuguo/suzu-ime/releases) 选择 `Audited-vX.Y.Z` 正式版。首次从上游切换时，手动安装对应平台的安装包并重启输入法及设置程序。上游客户端仍使用原更新源，同为 2.1.0 时也不会出现升级提示。

| 平台 | v2.1.0 安装包 | 签名状态 |
|---|---|---|
| Windows x64 | `suzu-windows-v2.1.0-x64.exe` | EXE 未签名 |
| macOS Apple Silicon | `suzu-macos-v2.1.0.pkg` | 应用使用 ad hoc 签名，PKG 未签名、未公证 |

每个安装包附带同名 `.sha256` 文件。管理员可在发布页核对源码、相对上游的改动和构建记录。哈希值能检查文件完整性，无法单独证明发布者身份。

安装后，在设置中检查更新。客户端每天最多自动检查一次，只提示更高的版本。首次启动会沿用原版的自动检查开关，更新缓存保存在独立的 `update_state.audited.json` 中。客户端只接受本仓库匹配标签、版本、文件名和下载地址的正式版，下载后校验 SHA-256。GitHub API 限流时，客户端从同一发布页获取标签和附件校验文件。Android、模型、词库和画廊保留原有来源。

## 首次发布 v2.1.0

1. 在 [Actions](https://github.com/atYuguo/suzu-ime/actions) 确认已为此 fork 启用工作流，允许发布任务用 `GITHUB_TOKEN` 写入仓库内容。工作流使用 GitHub 自动提供的令牌。
2. 确认 `origin` 指向 `atYuguo/suzu-ime`。`Suzu-ime-v2.1.0` 是上游审查基线 `3d5b656`，`Audited-v2.1.0` 指向包含本分支改动的提交。检查本地差异和标签后，依次推送分支和这一个发布标签。

   ```sh
   git remote get-url origin
   git diff --stat Suzu-ime-v2.1.0 Audited-v2.1.0
   git rev-parse Audited 'Audited-v2.1.0^{commit}'
   git push origin refs/heads/Audited
   git push origin refs/tags/Audited-v2.1.0
   ```

3. 在 Actions 查看 [Audited desktop release](../.github/workflows/audited-release.yml) 的运行记录。推送分支不会发布。新标签触发两个平台的测试和打包，全部通过后工作流创建一个包含四个附件的 Release，并标记为 Latest。请勿提前手动创建同名 Release。

## 后续版本

1. 审查新的上游版本并核对 `Suzu-ime-vX.Y.Z` 对应的提交。确保该上游标签在 fork 中存在，保留原始指向。将审查过的提交合入 `Audited`，保留更新源和发布流程，并复核相对上游的差异。
2. 确认 `macos/CMakeLists.txt` 和 `windows/Installer/version.txt` 的版本号均为 `X.Y.Z`，且高于已发布版本。工作流检查基线提交在构建历史中，代码审查由维护者完成。
3. 在 `Audited` 的目标提交上执行 `git tag -a Audited-vX.Y.Z -m "Suzu IME Audited vX.Y.Z"`，将示例里的 `X.Y.Z` 换成实际版本。依次推送分支和该标签。发布完成前保持远端 `Audited` 和标签指向同一提交。

临时网络错误可在 Actions 重跑失败的任务。发布阶段若留下草稿，先核对草稿及附件再处理。请勿覆盖已发布的标签或替换同版本安装包，客户端按版本号判断是否升级。
