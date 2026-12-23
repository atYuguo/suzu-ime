# Suzu 拼音（Hardened）· Fcitx 5

本机版面向 Ubuntu 26.04 amd64、Fcitx 5.1.19、librime 1.16.1。使用桌面版同一份 Suzu 输入方案、白霜词库、原生候选管线和模型名录。默认使用简体中文和全拼，未安装 AI 模型也能输入。构建针对本机 CPU 优化，换机器建议重新构建。

## 安装与升级

在仓库根目录运行以下命令。安装包不含下载脚本，缺少系统依赖时 APT 可能访问 Ubuntu 软件源。

```sh
sudo apt install ./tmp/linux-build/fcitx5-suzu_2.3.0.1+local3_amd64.deb
```

1. 关闭旧的 Suzu 设置，重启 Fcitx 5 或重新登录。首次安装时，在「Fcitx 5 配置」里添加 **Suzu 拼音（Hardened）**。已添加的用户无需重复操作。
2. 切换到 Suzu，等「正在部署词库」提示消失。部署期间按键交给应用。输入 `nihao`，空格选首项，数字或鼠标选其他项，Page Up / Page Down 翻页。退格逐字母删除，Esc 取消组字，主键盘和小键盘回车直接上屏原始英文。
3. 在 GNOME 搜索 **Suzu 设置**，或执行 `suzu-settings`。左上角可按功能或参数名筛选页面。

从 local1 或 local2 升级后，输入方案由朙月切换为白霜。旧的朙月用户词典保留在原位置，白霜有独立的词频数据。首次启动会将与旧版原件完全相同的 `default.custom.yaml` 改名为 `default.custom.yaml.local2`。手工修改过的补丁不会被覆盖，若其中仍强制使用朙月，请先备份并去掉该方案限制。已有模型和 Fcitx 开关会保留。

卸载前从 Fcitx 列表移除 Suzu，运行 `sudo apt remove fcitx5-suzu` 后重启 Fcitx。用户目录会保留。

## 使用模型

1. 在「模型」页点击 PG200 旁的「下载」。首次联网会单独询问，取消后不发起请求。也可点击文件夹按钮，依次选择本地权重和配套词表。
2. 完成后点击「使用」选择单模型并开启本地 AI。首批候选可能在模型加载期间使用普通拼音排序。在「AI 与排序」调整重排范围、首选门控和个人习惯参数。
3. 组合推理支持 PG200、PG100 和五个 Pleroma 模型。在 Syzygy 卡片中选预设或手动选两个模型，拖动比例并选择线程调度方式，点击「应用组合」。缺少模型时会先确认下载。点击某个模型的「使用」可切回单模型。
4. 万象 LTS 在模型页底部单独管理。启用后由 Rime Octagram 提供语法建议，修改后重新部署。
5. 取消下载会保留已接收的分片，可继续下载或在「状态与诊断」中清理。权重和词表分别核对大小与 SHA-256。万象 LTS 的校验值与 Hardened 桌面版锁定的附件 875041727 一致。本地导入同样校验。

原命令行导入入口仍可用于 PG200 或 PG100。请使用普通用户执行，并把示例路径换为实际文件。

```sh
/usr/lib/x86_64-linux-gnu/fcitx5/suzu/suzu-worker --import-model PG200 \
  /path/to/suzu-uer6-pg200.q8_0.gguf /path/to/suzu.vocab.txt
```

如果此前已选择 Pleroma 组合，导入后请在模型页点选单模型。

## 设置与平台差异

- **输入功能、快捷键、AI 与排序** 使用共享核心提供的字段、范围、默认值和校验。支持全拼、七种双拼、模糊音、中英混输、英文标点、简繁体、Emoji、个人习惯、候选排序。快捷键填写 Rime 键名后按回车确认。切换双拼和模糊音等操作会在下次激活 Suzu 时重新部署。
- **词库、候选映射、造词工坊** 支持白霜手动检查更新、预览导入 TXT / SCEL / Rime 词库、调整权重模式、词条校音、拼音或词语映射以及 YAML 规则的校验和预览。候选映射及造词规则仅在本机编辑。
- **方寸绘境、方寸画廊** 支持候选方向、页大小、注释、输入码位置、AI 状态、字体、间距和配色。应用主题前会确认，Fcitx 经典界面的主题和字体会影响其他输入法，可恢复原主题。GNOME 等桌面自行绘制的面板可能忽略布局或配色。桌面 ZIP 可导入颜色，动态挂件、自绘边框和画布没有移植。在线画廊使用官方源，不加载远程预览图。
- **同步与迁移** 读写与 Windows、macOS 兼容的 v1 设置备份，包含核心设置和候选映射，Linux 前端开关只在 Linux 恢复。联网授权和配对信息不进入备份。迁移可从只读的 Rime 快照目录导入 `.userdb.txt`，不会直接打开其他输入法正在使用的数据库。
- **状态与诊断、关于** 包含独立权限、线路选择与手动探测、数据位置、重新部署和手动检查 Hardened 发布版本。Linux 本机构建通过 DEB 升级。没有自动更新安装器、依赖应用上文的光标换词或已删除词恢复。系统 librime 1.16 不支持新版多整句候选和用户词典缓存刷新接口。

## 数据和联网

- 插件通过匿名 Unix 套接字对连接独立 `suzu-worker`。该进程启动时用 seccomp 禁止创建套接字、连接、监听或执行其他程序，限制失败直接退出。无论设置程序的网络权限如何，输入进程的限制始终生效。Fcitx 本身和其他插件独立运行。
- 不读取应用名、剪贴板或光标周围文本。Fcitx 将输入框标为密码、敏感、禁用输入法、数字或拨号时清除会话并直通按键。应用未标记的隐私场景请先切换到键盘布局。输入日志、选词语料、回放和推理日志在编译时关闭，旧开关文件也无法启用。用户词频和启用的个性化数据仍保存在本机。
- 数据位于 `${XDG_DATA_HOME:-$HOME/.local/share}/suzu-fcitx5`，必须归当前用户所有、权限 0700。Fcitx 选项位于 `${XDG_CONFIG_HOME:-$HOME/.config}/fcitx5/conf/suzu.conf`。不会改写 `fcitx5/rime`。
- 互联网、在线画廊、未签名外观及局域网同步默认关闭。设置页打开时只读本机状态。明确授权后，主动点击才会下载、探测或检查更新。模型优先使用选定的 Hugging Face 或 HF-Mirror，原站失败后按设置的顺序尝试两个摘要镜像。撤销授权会阻止后续请求，已发送的请求可能完成。画廊需要额外授权，校验 ZIP 长度、摘要、内容指纹与签名，未签名包需要单独授权，签名无效始终拒绝。
- 仅在可信网络中开启本次局域网同步。设置窗口使用 TCP 47321，接受私有、链路本地和回环地址，手动填 IP 配对，双方核对短码后建立信任。按设备设置词频、最近用词、冷词、设置与候选映射权限。映射默认关闭，双方开启后才交换。词频交换使用最近的本机快照，可先点「同步本机快照」并激活 Suzu。接收的快照由输入进程下次激活时合并。关闭窗口或停止同步会中断连接并保留配对。没有自动发现和后台监听。

## 本机构建与验证

下面的依赖准备需要 Ubuntu 软件源及 GitHub。已有本地固定版本依赖时可跳过下载。CMake 不会访问网络。使用与系统 librime 配套的 Boost 和 Rime 头文件。

```sh
sudo apt install build-essential cmake ninja-build git curl unzip libdigest-sha-perl \
  python3 python3-gi python3-cryptography gir1.2-adw-1 libgtk-4-bin dbus-daemon \
  fcitx5 libfcitx5core-dev libxkbcommon-dev librime-dev librime-plugin-octagram \
  libboost-dev darts libmarisa-dev libgoogle-glog-dev libyaml-cpp-dev libleveldb-dev libseccomp-dev libopencc-data
mkdir -p tmp/linux-deps
git clone --branch b11632 --depth 1 https://github.com/ggml-org/llama.cpp.git tmp/linux-deps/llama.cpp
git init tmp/linux-deps/rime-suzu
git -C tmp/linux-deps/rime-suzu fetch --depth 1 https://github.com/1zumiii/rime-suzu.git "$(cat android/trime/rime-suzu.ref)"
curl --proto '=https' --proto-redir '=https' -fL -o tmp/linux-deps/frost-23b6894fc9ff.zip \
  https://github.com/1zumiii/rime-suzu/releases/download/dict-packs/frost-23b6894fc9ff.zip
cmake -G Ninja -S linux -B tmp/linux-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX=/usr -DSUZU_LLAMA_DIR="$PWD/tmp/linux-deps/llama.cpp" \
  -DSUZU_RIME_SUZU_DIR="$PWD/tmp/linux-deps/rime-suzu" -DSUZU_DICT_CACHE="$PWD/tmp/linux-deps"
cmake --build tmp/linux-build --parallel 3
ctest --test-dir tmp/linux-build --output-on-failure
(cd tmp/linux-build && cpack -G DEB)
python3 -I linux/tests/package.py tmp/linux-build/fcitx5-suzu_2.3.0.1+local3_amd64.deb
DESTDIR="$PWD/tmp/linux-stage" cmake --install tmp/linux-build
python3 -I linux/tests/lan.py tmp/linux-stage/usr/lib/x86_64-linux-gnu/fcitx5/suzu
```

构建核对 llama.cpp 提交、方案提交和词库摘要。CTest 包含离线下载模拟、签名、备份、模型、敏感输入和旧方案迁移测试。安装包测试在临时 HOME 和独立 D-Bus 中启动系统 Fcitx 5。安装了 gtk4-broadwayd 时也检查 GTK 各页。局域网测试单独运行，只在 127.0.0.1 使用两个临时端口。
