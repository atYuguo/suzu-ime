# Suzu 拼音（Hardened）· Fcitx 5

本机开发版，目标为 Ubuntu 26.04 amd64、Fcitx 5.1.19、librime 1.16.1。使用 Fcitx 原生候选窗、系统朙月拼音和 Suzu 的原生候选管线。默认简体中文，不需要模型。此包针对构建机的 CPU 编译，其他机器建议重新构建。

## 安装和使用

在仓库根目录安装本机构建的包。APT 在缺少依赖时可能需要访问 Ubuntu 软件源。安装包没有联网脚本，也不会改写输入法列表。

```sh
sudo apt install ./tmp/linux-build/fcitx5-suzu_2.3.0.1+local2_amd64.deb
```

1. 重启 Fcitx 5 或重新登录。在「Fcitx 5 配置」的输入法列表添加 **Suzu 拼音（Hardened）**。若列表中没有，取消「仅显示当前语言」。原有 Rime 可以保留。
2. 切换到 Suzu，首次使用等词库部署提示消失。部署期间和服务不可用时，按键会直接交给应用。输入 `nihao`，用空格选首项，数字键或鼠标选其他项，用 PageUp / PageDown 翻页，Esc 取消。切换输入框时清除未完成的组字。
3. 在 GNOME 应用列表搜索 **Suzu 设置**，或在终端运行 `suzu-settings`。可以设置简繁体、候选方向、拼音注释和本地 AI，修改即时生效。未安装模型时可一直使用普通拼音。

按普通回车或小键盘回车可直接上屏输入的英文字母。组字时退格每次删除一个字母，Esc 取消本次组字。没有组字时，这些键交给应用处理。

已安装 `local1` 的用户也可从仓库根目录运行 `./linux/suzu-settings` 打开设置。要使用按键修复，请升级安装包并重启 Fcitx 5。已有用户词库和设置会保留。

卸载时先从 Fcitx 列表移除 Suzu，再运行 `sudo apt remove fcitx5-suzu` 并重启 Fcitx。个人数据会保留。

## 数据和联网

- 插件按需启动独立的 `suzu-worker`。它通过匿名 Unix 套接字对接收按键，返回预编辑、候选和上屏结果。没有公开的套接字路径或监听端口。超时不重放按键，下次输入会尝试重建会话。
- 后台进程在初始化输入核心前通过 seccomp 禁止创建套接字、连接、监听和执行其他程序。限制加载失败时直接退出。此版不提供网络开关、更新检查、在线资源、外观导入或局域网同步。限制作用于 Suzu 后台进程，系统 Fcitx 与其他插件各自独立。
- 不读取应用名称、光标周围文本或剪贴板。Fcitx 将输入框标为密码、敏感、禁用输入法、数字或拨号时，清除会话并直通按键。能否识别隐私窗口取决于应用是否提供这些标记。对未声明的敏感场景，请先切换到键盘布局。
- 正常输入仍会在本机保存 Rime 用户词频和 Suzu 近期选词、词对等个性化数据。Linux 构建关闭输入事件流、选词语料、回放、按键异常记录和推理日志，即使目录里有旧记录开关文件也不会打开。后台进程禁用核心转储。
- 用户数据位于 `${XDG_DATA_HOME:-$HOME/.local/share}/suzu-fcitx5`，目录必须归当前用户所有、权限为 0700。不会导入或改写 `fcitx5/rime`。首启只补齐缺失的方案补丁。Fcitx 选项保存在 `${XDG_CONFIG_HOME:-$HOME/.config}/fcitx5/conf/suzu.conf`。
- 系统 librime 1.16.1 缺少新版多整句候选和用户词典缓存刷新接口。此版禁用已删词条恢复，使用系统词库，未启用依赖白霜词库的候选生成。未移植其他平台的自绘候选窗、外观和同步界面。

## 可选的本地模型

已持有与仓库 `models.json` 匹配的 PG200 或 PG100 权重和词表时，使用普通用户运行以下命令。把示例路径替换成本地文件。使用 PG100 时同时更换模型 ID 和权重。

```sh
/usr/lib/x86_64-linux-gnu/fcitx5/suzu/suzu-worker --import-model PG200 \
  /path/to/suzu-uer6-pg200.q8_0.gguf /path/to/suzu.vocab.txt
```

导入器按安装包内的名录校验文件大小和 SHA-256，成功后将模型复制到私有目录并选中。在「Suzu 设置」中开启「本地 AI 重排」，切换离开再切回 Suzu。候选窗会显示模型状态。程序不会下载模型。

## 本机构建与验证

下面的依赖准备需要访问 Ubuntu 软件源和 GitHub。已有开发包和固定版本源码时，可以跳过下载。配置、编译与测试不下载模型、词库或依赖。使用与系统 librime 配套的 Boost 和 Rime 头文件。

```sh
sudo apt install build-essential cmake ninja-build git python3 python3-gi gir1.2-adw-1 dbus-daemon \
  fcitx5 libfcitx5core-dev libxkbcommon-dev librime-dev libboost-dev darts \
  libmarisa-dev libgoogle-glog-dev libyaml-cpp-dev libleveldb-dev libseccomp-dev \
  rime-data-luna-pinyin rime-data-stroke rime-prelude libopencc-data
git clone --branch b11632 --depth 1 https://github.com/ggml-org/llama.cpp.git tmp/llama.cpp
cmake -G Ninja -S linux -B tmp/linux-build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_PREFIX=/usr -DSUZU_LLAMA_DIR="$PWD/tmp/llama.cpp"
cmake --build tmp/linux-build --parallel 3
ctest --test-dir tmp/linux-build --output-on-failure
(cd tmp/linux-build && cpack -G DEB)
python3 -I linux/tests/package.py tmp/linux-build/fcitx5-suzu_2.3.0.1+local2_amd64.deb
```

构建核对 Hardened 固定的 llama.cpp 提交 `62df1815bc053066761f4eac58e288f23778e164`。CTest 在临时 HOME 中加载插件，测试候选、提交、受限输入、日志开关、错误模型拒绝和临时零权重模型加载。最后一条命令在独立 D-Bus 会话中运行系统 Fcitx 并测试解包后的插件，不安装软件、不切换当前桌面的输入法。两者都需要本地 Unix 套接字。测试不衡量正式模型的准确率或图形应用中的候选窗定位。
