# Linux 的私有 Rime 引擎

Fcitx5 版把 librime 1.18.0 和 Octagram 静态链接进 `libsuzu_input_core.so`。输入核心只导出 `suzu_*` C 接口，使用独立的数据目录。系统的 `librime.so`、插件目录和其他输入法配置均保持原样。librime 编译时关闭日志、外部插件和 Lua。启动时检查版本、Octagram 模块以及注册表中可用的 `grammar` 组件。

Suzu 固定版方案设置了 `translator/max_sentences: 16`。当拼音没有完全匹配的词条、需要组句时，Rime 最多生成 16 条整句供候选管线排序。未安装额外的语法模型或 AI 模型也可组句。首次从 1.16 升级时，输入核心在 Rime 更新 `installation.yaml` 之前检查旧版本，触发一次完整部署检查，以便重建格式过旧的 `*.prism.bin`。用户词库保留。

多整句搜索可能多次查询同一词组的语法分数。每个使用万象语法的翻译器按需分配最多 2 MiB 缓存，语境、词条、句尾标志均相同时才复用分数。冲突和超长键直接重新计算。缓存只接收 Rime 组句时的词条，不接入应用回读通道，不保存到磁盘，随翻译器释放。

## 准备源码

在仓库根目录执行。Ubuntu 26.04 需要 `libboost-regex-dev`、`libyaml-cpp-dev`、`libleveldb-dev`、`libmarisa-dev`、`libopencc-dev` 和 `libopencc-data`。其余前端依赖和配置、词典、llama.cpp 的准备步骤见 [Linux 构建说明](README.md)。

以下命令只在准备源码时运行。它从 GitHub 下载缺失的固定提交压缩包，并核对本地文件的 SHA-256。

```sh
cmake -DSUZU_RIME_CACHE="$PWD/tmp/rime-cache" -P linux/rime.cmake
```

| 项目 | 固定提交 | 许可 |
| --- | --- | --- |
| [librime 1.18.0](https://github.com/rime/librime/tree/1c0a468e7fff2b2763400abe1e892ed66d08b00e) | `1c0a468e7fff2b2763400abe1e892ed66d08b00e` | BSD-3-Clause |
| [librime-octagram](https://github.com/lotem/librime-octagram/tree/bd12863f45fbbd5c7db06d5ec8be8987b10253bf) | `bd12863f45fbbd5c7db06d5ec8be8987b10253bf` | GPL-3.0 |

两份源码与仓库 Android 子模块锁定的提交一致。下载地址、文件名和 SHA-256 统一定义在 [rime.cmake](rime.cmake) 中。打包时附带上游许可和 Darts-clone 声明。

## 离线构建

把缓存中的两个 `.tar.gz` 原样复制到离线构建机。其余依赖已按 README 放在 `tmp/linux-deps` 时，执行以下命令。配置和构建阶段只读本地缓存，每次配置均验证压缩包，缺失或摘要不符即停止。

```sh
IME_DEPS="$PWD/tmp/linux-deps" cmake -G Ninja -S linux -B tmp/linux-build \
  -DSUZU_RIME_CACHE="$PWD/tmp/rime-cache" -DCMAKE_INSTALL_PREFIX=/usr \
  -DCMAKE_BUILD_TYPE=Release
cmake --build tmp/linux-build --parallel 2
ctest --test-dir tmp/linux-build --output-on-failure
(cd tmp/linux-build && cpack -G DEB)
```

用 `readelf -d tmp/linux-build/input-core/libsuzu_input_core.so` 可核对动态依赖。Ubuntu 26.04 上保留系统的 LevelDB、Marisa、OpenCC 和 yaml-cpp。输入核心不应依赖系统 Rime、Octagram 或 Lua。
