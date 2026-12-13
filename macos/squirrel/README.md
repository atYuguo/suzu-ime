# 鼠须管与万象全拼的 Suzu 离线模块

本分支以 [Suzu IME v1.6.0](https://github.com/1zumiii/suzu-ime/releases/tag/Suzu-ime-v1.6.0) 为基线，提交为 `074f9909b7c8881111ae4b8e853da6723d54605a`。基线 `d169a9e` 相对该标签只改动了上游 README。上游已移除原 Lua 接口，本目录新增适用于标准版万象全拼的接口。验证环境为 arm64、鼠须管 1.1.2、librime 1.16.0、Lua 5.4.6、万象 18.2.1。

## 相对上游的修改

| 文件 | 功能 |
| --- | --- |
| `core/CMakeLists.txt`、本目录的 `CMakeLists.txt` | 新增默认关闭的构建选项，限制平台及依赖，固定资源摘要，只导出 Lua 入口。 |
| `module.cpp`、`suzu_wanxiang.lua`、`wanxiang.patch.yaml` | 新增 Lua 5.4 接口、会话生命周期、全拼检查、词图搜索与联合排序。先在万象自定义短语之后取候选，最后在去重之后显示标记。 |
| `build_lexicon.py`、`core/lexicon/lexicon.cpp` | 将万象公开词典转为独立索引输入，禁用该模块的简拼和前缀补全路径。 |
| `verified_asset.h`、`verified_files.h`、`core/model/` | 统一校验本地文件，允许从内存流读取词表。离线模块不枚举和修改宿主其他线程。 |
| `core/runtime/engine.cpp`、`core/runtime/log.cpp` | 在离线模式下限制词库来源，降低无上下文门槛，关闭日志及回放开关。各模式在卸载和关闭时清理待处理的上文。 |
| `llama-offline.patch` | 修改固定版本的 llama.cpp 源码副本，禁用动态后端发现、宿主异常处理器替换和外部调试器调用。 |

上游客户端、其他平台及其发行包没有自动启用这些改动。配套项目 `wanxiang-suzu` 提供完整的全拼和外观配置。单独构建时可使用下方命令。

## 部署范围与隐私

| 检查对象 | 发现与处理 |
| --- | --- |
| 上游 macOS 客户端 | `SuzuInput/Sources/App/UpdateNotifier.swift` 和 `Shared/Sources/AppUpdater.swift` 会检查 GitHub 更新。设置程序的 ModelLibrary、PleromaDownloads、DictStore 会下载权重、语法模型或词库。检查到的请求用于更新与资源下载，未见将输入正文放入这些请求的逻辑。此构建不含上述客户端与网络组件。 |
| 其他平台 | Windows 和 Android 也有更新和下载代码。Android 的核心守护进程使用回环 TCP。仅对这些入口做了源代码排查，未构建、部署或验证其他平台。 |
| 输入与日志 | 上游 HostContextReader 具有辅助功能读取路径。原生 RerankProcessor 可经标志文件开启明文语料和回放，运行时还可写临时日志。模块不链接主机文本读取、个性化记录、回放、压缩命令和守护进程，关闭运行时文件日志与回放环境变量。未使用剪贴板或新增辅助功能权限。 |
| 推理依赖 | 仅静态 CPU 后端。关闭 RPC、网络工具、服务器及动态后端搜索，移除异常时启动外部调试器、替换宿主异常处理器的逻辑。避免枚举和调整鼠须管其他线程。 |
| 模型加载 | 原核心的架构及词表长度检查不足以鉴别同长度篡改。构建时从 `models.json` 提取两套文件的大小与完整 SHA-256，解析前复核。拒绝符号链接、非常规文件和组或其他用户可写的文件。通过同一文件描述符加载模型，从已校验的内存读取词表。运行时使用模块同目录中的本地文件。 |

Lua 仅将当前全拼、同一 Rime 会话的近期汉字上屏内容和万象候选交给本进程内的搜索和打分接口。上下文最多 24 个汉字，相隔超过 10 秒后下次使用时失效，非汉字上屏、切换开关、未处理的按键等会清空上下文。模型缓存驻留在内存中，空闲 60 秒后卸载。未承诺将内存物理抹零。宿主和万象原有的用户词库、统计和日志机制继续工作。同步由使用者自行配置。若将同步目录指向云盘，手动同步可能上传词库等数据。

若需关闭鼠须管的 [Sparkle 自动检查](https://sparkle-project.org/documentation/customization/)，可运行 `defaults write im.rime.inputmethod.Squirrel SUEnableAutomaticChecks -bool false`。手动检查更新依然可以联网，以后需手动关注安全更新。模块使用本机 ad hoc 签名，信任边界包括当前账户可修改的 Rime 配置、Lua、动态库、系统库和宿主。哈希校验不能防止有权替换模块本身的本机程序。断网只用于隔离测试，未更改系统防火墙。

## 全拼配置与效果

`wanxiang.patch.yaml` 是合入现有 `patch` 的片段。保留标准全拼、六候选、原用户词典、手动排序和简繁转换。开启 `translator/contextual_suggestions`，继续使用本机 `wanxiang-lts-zh-hans.gram`。Suzu 在自定义短语后、万象上下文学习和手动排序前工作。万象方案升级时应复核过滤器索引 4 和注释格式。末尾的标记过滤器在手动排序及去重后加注释。Control + Shift + 5 切换当前会话的 Suzu，万象的语法建议仍开启。

| 标记 | 含义 |
| --- | --- |
| ◇ | Suzu 已评估该词句，保留其在本组的位置。 |
| ◆ | Suzu 调整了原候选在本组的位置，包括新增候选导致的顺延。 |
| ✦ | Suzu 在本次比较的万象候选之外补入的整句。 |
| 无 | 没有采用 Suzu 的评估结果，包括短词、拼写未完成、加载中或超时等情形。 |

标记只出现在候选注释里。后续的万象上下文学习和手动排序仍可改变显示顺序。例如 `keguanshishi` 可能显示“客观事实 ◇”，`jinzhishiyong` 可能显示“禁止使用 ◆”，`meitianlianxiyigexiaoshi` 可能显示“每天练习一个小时 ✦”。已学会的词、机器负载及输入上文都会影响结果。

- 从万象首位开始，只比较连续、全码匹配、等长的汉字候选，最多 12 个。上文不足两个汉字时，至少四字才介入。上文充足时仍对多候选短词打分。
- 四至十二字的全拼可搜索整句，即使万象只提供一个完整候选。每段最多取七个同音词，搜索宽度为一。保留显式分音符，关闭 Suzu 简拼、尾音补全和英文词库。搜索与万象首选一致且没有其他可比候选时，直接复用搜索结果。
- 新词句须与万象首选等长且模型分不低于它。联合排序沿用 `unified_order` 和 `unified_gate_top`，排名先验 0.35，换首选所需的模型分差为 1.5，原首选为单字或用户词时至少 2.5。自定义短语保留在前，手动置顶仍可覆盖排序。
- 搜索和联合打分共用 22 毫秒等待预算。超时或模型不可用时沿用万象。搜索词库在后台校验并加载，未就绪或损坏时仍可用已就绪的模型给万象现有多候选打分。空闲卸载后首次使用可能暂时没有标记。

### 整句测试

用鼠须管自带的 librime、Lua 和 Octagram 插件，在禁止联网的测试进程中对比两份无用户词库的配置。两版都使用万象语法建议和 PG200。旧版只对已有候选重排，无足够上文时要求至少六字。每条样例新建会话，一次设入完整拼音并取第一页。[逐条结果](sentence-cases.tsv) 保留了指定目标、实际首选、标记和微秒计时。

| 样例 | 原重排版首选命中 | 整句版首选命中 |
| --- | ---: | ---: |
| 少于四字 | 7/8 | 7/8 |
| 四至五字 | 126/133 | 128/133 |
| 六字及以上 | 40/49 | 44/49 |
| 合计 | 173/190 | 179/190 |

182 条四字及以上样例中，180 条首选出现标记，11 条的首页有新候选，6 条新候选成为首选。全组从设入拼音到读取候选的中位时间由 3.5 增至 11.3 毫秒，P95 由 14.1 增至 27.5 毫秒。总耗时包含 Rime 和万象的处理，22 毫秒仅约束 Suzu 的推理等待。样例用于选型和回归，包含同音歧义和一条将“保持”错拼为 `baoshi` 的原始样例，保留它以便与旧结果对照。结果不能代表个人日常输入准确率。

另用逐键回放验证了三种标记、普通和新增候选上屏、后退补字、开关、简拼与未完成音节旁路、手动置顶和重置、上文超时。标记由 librime 的候选注释验证。这些测试未覆盖系统候选窗的绘制。

### 上文短词测试与模型选型

用鼠须管自带的 librime、Lua 和 Octagram 插件，在独立配置副本上测试。各配置从空用户词库开始。逐条新建会话，设置上文全拼，空格提交首选，再设置目标全拼并读取候选。150 个人工样例中有 4 条未得到指定上文，保留在 [逐条记录](cases.tsv) 中，未纳入后续词命中率。

| 测试组 | 原配置 | 仅启用万象上下文建议 | 加 PG100 | 加 PG200 |
| --- | ---: | ---: | ---: | ---: |
| 第一组 | 65/86 | 77/86 | 79/86 | 81/86 |
| 第二组 | 45/60 | 56/60 | 57/60 | 57/60 |
| 合计 | 110/146 | 133/146 | 136/146 | 138/146 |

选用体积较小且本次合计命中最多的 UER6-PG200 Q8_0。整句版在禁止网络访问的进程中复测，146 个有效上下文样例仍命中 138 个，目标词输入到读取候选的中位时间约 4.6 毫秒，P95 约 6.4 毫秒。计时均不含用户逐键输入与系统候选窗绘制。

## 构建与复核

依赖为 llama.cpp b11632，提交 `62df1815bc053066761f4eac58e288f23778e164`，以及 Lua 5.4.6 头文件。Lua 源码包 SHA-256 为 `7d5ea1b9cb6aa0b59ca3dde1c6adcb57ef83a1ba8e5432c0ecd06bf439b3ad88`。构建需要 macOS 13 或更新系统、Apple Silicon、Xcode Command Line Tools、CMake 3.20 以上和 Python 3.9 以上。在仓库根目录执行以下命令获取构建材料。离线构建可预先准备相同文件。仅在专用的干净副本上应用一次补丁。

```sh
mkdir -p build/deps
git clone --depth 1 --branch b11632 https://github.com/ggml-org/llama.cpp.git build/deps/llama.cpp
test "$(git -C build/deps/llama.cpp rev-parse HEAD)" = 62df1815bc053066761f4eac58e288f23778e164 || exit 1
git -C build/deps/llama.cpp apply "$PWD/macos/squirrel/llama-offline.patch"
curl -fL https://www.lua.org/ftp/lua-5.4.6.tar.gz -o build/deps/lua-5.4.6.tar.gz
echo '7d5ea1b9cb6aa0b59ca3dde1c6adcb57ef83a1ba8e5432c0ecd06bf439b3ad88  build/deps/lua-5.4.6.tar.gz' | shasum -a 256 -c - || exit 1
tar -xzf build/deps/lua-5.4.6.tar.gz -C build/deps
```

`build_lexicon.py` 只从万象的 `zi`、`jichu` 和 `duoyin` 三份基础词典生成无声调全拼副本，保留原始权重，不读用户词库。不同时间下载的词典可能产生不同的索引。编译时固定副本大小和哈希，运行时只解析校验通过的字节。更新基础词库后如需同步更新 Suzu 搜索词库，须重建并重新签名匹配的库。

```sh
mkdir -p build/offline
python3 macos/squirrel/build_lexicon.py "$HOME/Library/Rime/dicts" build/offline/wanxiang.lex
cmake -S core -B build/offline -DCMAKE_BUILD_TYPE=Release \
  -DSUZU_LLAMA_DIR="$PWD/build/deps/llama.cpp" \
  -DSUZU_LUA_INCLUDE="$PWD/build/deps/lua-5.4.6/src" \
  -DSUZU_WANXIANG_LEXICON="$PWD/build/offline/wanxiang.lex" \
  -DSUZU_BUILD_DAEMON=OFF -DSUZU_SQUIRREL_OFFLINE=ON
cmake --build build/offline --target suzu_offline -j6
so=build/offline/squirrel/suzu_full.so
codesign --force --sign - --identifier local.suzu.wanxiang.full "$so"
codesign --verify --strict "$so"
otool -L "$so"
nm -gU "$so"
nm -u "$so"
```

签名标识和编译环境变化会影响成品哈希。参考构建仅导出 `luaopen_suzu_full`，动态查找项限 Lua API，依赖为 libSystem、libc++、Accelerate。未发现网络、启动子进程或动态加载后端的导入。运行中的鼠须管已映射模块、PG200 和万象语法模型，进程抽查未见 IPv4/IPv6 套接字。检查范围限于这次构建和观察时段。

从仓库根目录的 `models.json` 选择 PG200 或 PG100，按对应 revision 获取 `file` 与 `file.vocab.txt`，校验摘要后分别命名为 `suzu.gguf` 和 `suzu.vocab.txt`。在隔离目录放入匹配的 `suzu.gguf`、`suzu.vocab.txt`、`wanxiang.lex` 和 `suzu_full.so` 后，可用 Lua 5.4.6 运行 `test_offline.lua`，参数为模块的绝对路径。第二参数 `invalid` 用于损坏或缺失模型或词表的副本，`badlex` 用于损坏或替换为符号链接的词库，`cold` 用于验证加载中退出。本次同尺寸篡改三种资源、词库符号链接、连续十次加载中退出、Lua 语法校验和三组核心逻辑测试均通过。

安装时将上述四个文件置于 Rime 用户目录的 `lua/suzu/` 下，目录权限为 700，模块权限 500，数据权限 400。把 `suzu_wanxiang.lua` 放在 `lua/` 下，并在 `wanxiang.custom.yaml` 的 `patch` 内合入本目录的 YAML 片段。重新部署后检查生成方案中两个过滤器的位置、快捷键及语法建议。不要原地覆写进程已映射的文件。

## 回退

临时关闭 Suzu 可按 Control + Shift + 5。安装前先在仓库外备份 Rime 用户目录。要解除绑定，可还原备份中的定制 YAML 与 Lua，或只移除 Suzu 片段，再重新部署。保留后来学习的词库。若调整过自动检查偏好，请按安装前的值恢复，原来没有该项时使用 `defaults delete im.rime.inputmethod.Squirrel SUEnableAutomaticChecks`。
