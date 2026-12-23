# Suzu 拼音（Hardened）· Fcitx 5

本机版面向 Ubuntu 26.04 amd64、Fcitx 5.1.19、内置 librime 1.18.0 和 Octagram。使用桌面版同一份 Suzu 输入方案、白霜词库、原生候选管线和模型名录。默认使用简体中文和全拼，未安装 AI 模型也能输入。构建针对本机 CPU 优化，换机器建议重新构建。

## 安装与升级

在仓库根目录运行以下命令。安装包不含下载脚本。此命令禁止 APT 下载，首次安装时须先准备好系统依赖。

```sh
sudo apt install --no-download ./tmp/linux-build/fcitx5-suzu_2.3.0.1+local11_amd64.deb
```

1. 安装或升级到 local11 后，请重启 Fcitx 5 或重新登录，以加载新版插件和推理进程。首次安装时，在「Fcitx 5 配置」里添加 **Suzu 拼音（Hardened）**。已添加的用户无需重复操作。
2. 切换到 Suzu，等「正在部署词库」提示消失。部署期间按键交给应用。输入 `nihao`，空格选首项，数字或鼠标选其他项，Page Up / Page Down 翻页。退格逐字母删除，Esc 取消组字，主键盘和小键盘回车直接上屏原始英文。
3. 在 GNOME 搜索 **Suzu 设置**，或执行 `suzu-settings`。左上角可按功能或参数名筛选页面。

从 local10 或更早版本升级到 local11 后，首次部署会检查并重建过期的拼音索引，保留用户词库。不替换系统的 Rime 或其他输入法使用的组件。需要组句时，白霜方案最多生成 16 条整句供排序。详见[私有引擎说明](RIME.md)。

从 local7 升级到 local8 或更新版本后，请**注销并重新登录 GNOME**，让新版扩展与绘制程序一起生效。候选窗、方寸绘境和画廊预览会按屏幕的实际缩放比例绘制，包括 125% 等分数缩放。保留原来的主题、字号和字重，无需重新设置。

从 local1 或 local2 升级后，输入方案由朙月切换为白霜。旧的朙月用户词典保留在原位置，白霜有独立的词频数据。首次启动会将与旧版原件完全相同的 `default.custom.yaml` 改名为 `default.custom.yaml.local2`。手工修改过的补丁不会被覆盖，若其中仍强制使用朙月，请先备份并去掉该方案限制。已有模型和 Fcitx 开关会保留。

卸载前从 Fcitx 列表移除 Suzu，运行 `sudo apt remove fcitx5-suzu` 后重启 Fcitx。用户目录会保留。

## 自绘候选窗与方寸绘境

自绘候选窗适配本机的 **GNOME Shell 50 / Wayland**。安装包会把 Suzu 扩展放入系统扩展目录。安装和升级均不改动当前会话或其他输入法。

1. 安装 DEB 后，注销并重新登录 GNOME，让桌面发现新扩展并加载新版 Fcitx 插件。已有 Kimpanel 可以继续使用。
2. 打开 **Suzu 设置 → 方寸绘境 → 候选**，保持「Suzu 自绘候选窗」打开，点击「GNOME 桌面扩展」旁的 **启用扩展**。若系统关闭了扩展总开关，可在 GNOME「扩展」中手动开启，再回到本页刷新状态。
3. 打开 **方寸画廊**，点击主题卡片预览动画，点击「应用」切换外观。新用户首次打开设置会离线校验并应用「奶油画室」。从旧版升级会保留已有设置，可手动选择「奶油画室」「樱下小憩」或「星夜初雪」。
4. 在输入框输入 `nihao`，使用数字键、空格、鼠标点击选词，用翻页箭头、滚轮或 Page Up / Page Down 翻页。光标移动时面板跟随，靠近屏幕下沿时会尝试在上方显示。Esc、上屏和失焦会收起候选窗。

「方寸绘境」的固定预览使用示例词。可以切换预览底色、高亮项，暂停动画或拖动挂件。候选方向、页大小、输入码位置、注释和状态开关自动保存。其余调整先进入草稿，点「应用」保存，点「取消」恢复。显示 AI 状态需要开启本地 AI。

- **文字、布局、阴影** 可调字体、各级字重、颜色与透明度、间距、圆角、四边描边和面板或选中项的阴影。
- **背景、挂件、边框** 支持背景对齐、重复、滚动、蒙版，GIF / APNG 挂件、翻转、去背景、像素还原，整图九宫格及边角分片。打开「个性装饰」后可编辑这些选项，关闭后保留素材，两种模式分别记忆基础样式。
- **方寸画廊** 支持搜索、筛选、收藏、排序、重命名、覆盖、保存当前、批量选择或拖放 ZIP、导出和更新。删除画廊条目不影响正在使用的副本。自制或修改后导出的包无官方签名，在另一台设备上导入需要单独授权。旧版仅导入过配色的主题可以继续使用，恢复原始素材需重新导入 ZIP。

重启后扩展未启用、没有有效的光标位置、桌面不兼容或自绘进程没有及时响应时，Suzu 使用 Fcitx 候选窗。关闭「Suzu 自绘候选窗」也能立即恢复 Fcitx 显示。只有单独确认「应用配色」才会改变 Fcitx 经典界面及其他使用该界面的输入法。字体回退、系统阴影和桌面缩放由 Linux 实现，与 Windows/macOS 有细微区别。

## 使用模型

1. 在「模型」页点击 PG200 旁的「下载」。首次联网会单独询问，取消后不发起请求。也可点击文件夹按钮，依次选择本地权重和配套词表。
2. 完成后点击「使用」选择单模型并开启本地 AI。首批候选可能在模型加载期间使用普通拼音排序。在「AI 与排序」调整重排范围、首选门控和个人习惯参数。
3. 组合推理支持 PG200、PG100 和五个 Pleroma 模型。在 Syzygy 卡片中选预设或手动选两个模型，拖动比例并选择线程调度方式，点击「应用组合」。缺少模型时会先确认下载。点击某个模型的「使用」可切回单模型。
4. 万象 LTS 在模型页底部单独管理。启用后由 Rime Octagram 提供语法建议，修改后重新部署。
5. 取消下载会保留已接收的分片，可继续下载或在「状态与诊断」中清理。权重和词表分别核对大小与 SHA-256。万象 LTS 的校验值与 Hardened 桌面版锁定的附件 875041727 一致。本地导入同样校验。

双模型同时参与排序时，连续输入会优先显示已有候选。每次模型请求的前台等待窗口最多 16 毫秒，打分和生成共用窗口。一次按键可能发出多次请求。超过窗口的任务在后台继续，后续按键可抢占过时任务。启用误触纠错时，停顿约 105 毫秒后才开始纠错。

输入拼音后立即按普通空格，首屏未翻页、未移动高亮和光标、未部分选词时，会尝试使用当前这一键已算好的结果。双模型打分或生成尚未完成时最多额外等 12 毫秒，命中后只读缓存重排。未赶上就选原首项。空格不会等待延迟纠错，按数字或鼠标选词仍按看到的候选上屏。

补刷通知仅在原有匿名本机套接字上传递一个数字令牌。引擎只在最后一次编辑后 400 毫秒内补刷仍在输入的首屏，最多三次。选词、翻页、取消或切换输入框会让旧令牌失效。诊断中的 `deferred` 统计转到后台的等待次数，不记录输入内容。卡死检测和 Fcitx 通信超时仍然生效。

原命令行导入入口仍可用于 PG200 或 PG100。请使用普通用户执行，并把示例路径换为实际文件。

```sh
/usr/lib/x86_64-linux-gnu/fcitx5/suzu/suzu-worker --import-model PG200 \
  /path/to/suzu-uer6-pg200.q8_0.gguf /path/to/suzu.vocab.txt
```

如果此前已选择 Pleroma 组合，导入后请在模型页点选单模型。

## 光标前文和换词

打开 **Suzu 设置 → AI 与排序 → 本地 AI 重排**，在「光标与上文」中按需授权。两个开关默认关闭。取消授权、切换输入框或进入受限输入框后，旧候选不能继续换词。关闭回读会同时关闭换词。

- **读取光标前文** 使用应用向 Fcitx 提供的新文本。只在当前输入框有焦点且没有选区时取光标前最多 160 个 UTF-16 代码单元。组字期间保持原语境，避免把预编辑拼音当作正文。点击、移动光标、粘贴或撤销后，应用提供的新文本会更新排序依据。未授权、应用不支持或可用汉字不足时，使用当前会话的上屏历史。可在支持回读的编辑器里，试着在“感谢老师的耐心”后输入 `zhidao`，观察“指导”的排名。
- **光标换词** 需另行授权。将光标移到要改的汉字前，停顿约 80 毫秒，或按 `Ctrl+Alt+.`。此功能另外取光标前最多 40 个、后最多 24 个 Unicode 码位，使用本机模型和词库生成同音候选。换词菜单由 Fcitx 显示，标注替换范围。按数字键或点击候选才替换，Esc 取消。焦点、选区或附近文字发生变化时丢弃旧结果。普通拼音候选仍可使用 Suzu 自绘窗。
- 应用需要支持 Fcitx 周围文本上报和删除。请先在普通文本中试用。Fcitx 分两步请求删除和插入，若应用忽略删除、期间切换焦点或撤销权限，替换可能不完整。遇到此类应用可单独关闭换词，保留前文回读。

## 设置与平台差异

- **输入功能、快捷键、AI 与排序** 使用共享核心提供的字段、范围、默认值和校验。支持全拼、七种双拼、模糊音、中英混输、英文标点、简繁体、Emoji、个人习惯、候选排序。快捷键填写 Rime 键名后按回车确认。切换双拼和模糊音等操作会在下次激活 Suzu 时重新部署。
- **词库 → 附加词库** 离线显示安装包名录中的「萌娘百科」和「口语句式」。点击「下载并启用」并授权后从 GitHub 下载，原站失败时尝试备用镜像。校验大小和 SHA-256 后，萌娘百科只补充生词，口语句式保留原权重。安装后可离线停用、重新启用或移除。更改后切走再切回 Suzu，等待部署完成。
- **词库、候选映射、造词工坊** 支持白霜手动检查更新、预览导入 TXT / SCEL / Rime 词库、调整权重模式、词条校音、拼音或词语映射以及 YAML 规则的校验和预览。候选映射及造词规则仅在本机编辑。
- **同步与迁移** 读写与 Windows、macOS 兼容的 v1 设置备份，包含核心设置和候选映射，Linux 前端开关只在 Linux 恢复。联网授权、光标回读与换词权限和配对信息不进入备份。迁移可从只读的 Rime 快照目录导入 `.userdb.txt`，不会直接打开其他输入法正在使用的数据库。
- **状态与诊断、关于** 包含独立权限、线路选择与手动探测、数据位置、重新部署和手动检查 Hardened 发布版本。Linux 本机构建通过 DEB 升级。设置窗口尚无自动更新安装器和已删除词恢复页面。

## 数据和联网

- 插件通过匿名 Unix 套接字对连接独立 `suzu-worker`。该进程启动时用 seccomp 禁止创建套接字、连接、监听或执行其他程序，限制失败直接退出。无论设置程序的网络权限如何，输入进程的限制始终生效。Fcitx 本身和其他插件独立运行。
- 自绘插件通过匿名 Unix 套接字对连接独立 `suzu-panel`。它在本机会话总线上核对 GNOME Shell 进程并移交另一端匿名套接字。扩展检查 Fcitx 服务、父进程和包内程序路径。交接后渲染进程关闭总线连接，对全部线程安装 seccomp 限制，之后才接收候选。它接收显示所需的文字、标志和位置，扩展只接收像素与几何信息，返回序号、点击和翻页等事件。候选数据不会在会话总线上广播，也不写入主题或设置。
- 不读取应用名或剪贴板。光标回读与换词只使用授权范围内的文字，经匿名通道在内存中处理。原文不送到自绘进程，不写入日志，也不用于联网或同步。终端标志会禁用回读和换词。Fcitx 将输入框标为密码、敏感、禁用输入法、数字或拨号时清除会话并直通按键。应用未标记的隐私场景请先切换到键盘布局。输入日志、选词语料、回放和推理日志在编译时关闭，旧开关文件也无法启用。用户词频和启用的个性化数据仍保存在本机。
- 数据位于 `${XDG_DATA_HOME:-$HOME/.local/share}/suzu-fcitx5`，必须归当前用户所有、权限 0700。Fcitx 选项位于 `${XDG_CONFIG_HOME:-$HOME/.config}/fcitx5/conf/suzu.conf`。不会改写 `fcitx5/rime`。
- 互联网、在线画廊、未签名外观及局域网同步默认关闭。设置页打开时只使用本机数据。明确授权后，主动点击才会下载、探测或检查更新。模型优先使用选定的 Hugging Face 或 HF-Mirror，原站失败后按设置的顺序尝试两个摘要镜像。撤销授权会阻止后续请求，已发送的请求可能完成。画廊需要额外授权，校验 ZIP 长度、摘要、内容指纹与签名，未签名包需要单独授权，签名无效始终拒绝。
- 画廊在本机 `gallery/` 保存外观库，`appearance.json` 与 `skins/` 保存当前外观。ZIP 最大 64 MiB，单图最大 32 MiB、边长 4096、单帧 800 万像素、动图最多 240 帧且累计 2400 万像素。导入会检查路径、素材格式、解码预算和签名。
- 「在线画廊」与「允许访问互联网」同时开启后才可手动刷新。官方源失败时可尝试 Hardened 镜像，镜像目录仅接受公钥验签条目。点击在线卡片时才会向原站获取预览图。自定义源填写完整的 HTTPS `catalog.json` 地址，限域名与 443 端口，资源限于同源同目录及其子目录，不接受重定向，不使用官方镜像。自定义源和网络权限只在本机保存。
- 仅在可信网络中开启本次局域网同步。设置窗口使用 TCP 47321，接受私有、链路本地和回环地址，手动填 IP 配对，双方核对短码后建立信任。按设备设置词频、最近用词、冷词、设置与候选映射权限。映射默认关闭，双方开启后才交换。词频交换使用最近的本机快照，可先点「同步本机快照」并激活 Suzu。接收的快照由输入进程下次激活时合并。关闭窗口或停止同步会中断连接并保留配对。没有自动发现和后台监听。

## 本机构建与验证

下面的依赖准备需要 Ubuntu 软件源及 GitHub。已有本地固定版本依赖时可跳过下载。下方显式运行的 `-P linux/rime.cmake` 下载并校验缺少的源码包。常规 CMake 配置与构建只使用本地文件。

```sh
sudo apt install build-essential cmake ninja-build git curl unzip libdigest-sha-perl \
  python3 python3-gi python3-pil python3-cryptography gir1.2-adw-1 libgtk-4-bin dbus-daemon \
  fcitx5 libfcitx5core-dev libxkbcommon-dev libboost-regex-dev libopencc-dev \
  libmarisa-dev libyaml-cpp-dev libleveldb-dev libseccomp-dev libopencc-data
mkdir -p tmp/linux-deps
cmake -DSUZU_RIME_CACHE="$PWD/tmp/rime-cache" -P linux/rime.cmake
git clone --branch b11632 --depth 1 https://github.com/ggml-org/llama.cpp.git tmp/linux-deps/llama.cpp
git init tmp/linux-deps/rime-suzu
git -C tmp/linux-deps/rime-suzu fetch --depth 1 https://github.com/1zumiii/rime-suzu.git "$(cat android/trime/rime-suzu.ref)"
curl --proto '=https' --proto-redir '=https' -fL -o tmp/linux-deps/frost-23b6894fc9ff.zip \
  https://github.com/1zumiii/rime-suzu/releases/download/dict-packs/frost-23b6894fc9ff.zip
cmake -G Ninja -S linux -B tmp/linux-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX=/usr -DSUZU_RIME_CACHE="$PWD/tmp/rime-cache" -DSUZU_LLAMA_DIR="$PWD/tmp/linux-deps/llama.cpp" \
  -DSUZU_RIME_SUZU_DIR="$PWD/tmp/linux-deps/rime-suzu" -DSUZU_DICT_CACHE="$PWD/tmp/linux-deps"
cmake --build tmp/linux-build --parallel 3
ctest --test-dir tmp/linux-build --output-on-failure
(cd tmp/linux-build && cpack -G DEB)
python3 -I linux/tests/package.py tmp/linux-build/fcitx5-suzu_2.3.0.1+local11_amd64.deb
python3 -I linux/tests/shell.py tmp/linux-build/fcitx5-suzu_2.3.0.1+local11_amd64.deb
DESTDIR="$PWD/tmp/linux-stage" cmake --install tmp/linux-build
python3 -I linux/tests/lan.py tmp/linux-stage/usr/lib/x86_64-linux-gnu/fcitx5/suzu
```

构建核对 llama.cpp 提交、方案提交和词库摘要。CTest 包含离线渲染、匿名通道、动态素材、主题包、画廊授权、离线下载模拟、签名、备份、单模型、双模型长句输入与异步补刷、快速空格选词、回读、光标换词、敏感输入、旧索引升级和多整句候选测试。安装包测试在临时 HOME 和独立 D-Bus 中启动系统 Fcitx 5。安装了 gtk4-broadwayd 时也检查 GTK 各页。可选的 `shell.py` 要求 GNOME Shell 50，在独立的无头 Wayland 和临时 HOME 验证扩展、鼠标、滚轮、动态主题、敏感框与回退，不操作当前桌面。局域网测试单独运行，只在 127.0.0.1 使用两个临时端口。
