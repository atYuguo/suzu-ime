# 在 Mac 上试用和还原

> **新版可直接启用 `qa5`。** 打开「设置 → 模型与推理 → 中文优先」，校验完成后会自动部署。无需执行下方手动步骤，关闭开关即可恢复。需要手动对比其他配置时，请先关闭此开关。[使用说明](../../../macos/README.md#中文优先)

旧版可选择 PG100 和万象，导入 [five 的可见参数](five.suzu-settings.json)，再合并 [qa5 的方案补丁](qa5.rime_ice.custom.yaml)。漏掉补丁就只复现了 `five`。如果主要输入短句，选择「综合增强」和万象，导入 [ui](ui.suzu-settings.json) 即可复现 `general-ui`。两套方案都关闭了误触纠错，适用于拼音按对的场景。

这些文件供你自行选择。研究期间没有动你的个人配置，也没有把任何模型安装进正在使用的输入法。先看[主报告](../../ai-wanxiang.md)判断是否需要调整。以下只适用于本次验证的白霜、简体全拼方案。

## 第一步　选模型

打开 Suzu 的「设置 → 模型与推理」，打开「启用 AI 排序」，选「单模型」中的 **Suzu-UER12-PG100**。在同页的「语法模型」中启用 **万象 LTS 简体中文**。需要时在单模型行点下载或使用，语法模型支持「从文件选择」。本次核对了[七个 AI 模型、两份字表](../first/pleroma.json)以及[万象的固定版本](../../../macos/SuzuSettings/Sources/Models/ModelLibrary.swift#L95)。文档不附带模型二进制文件。AI 的百分比只用于联合推理，万象是独立开关。若改为对照的「综合增强」，在「联合推理」中选择该预设即可。

手动模式下，[AI 排序](../../../macos/SuzuSettings/Sources/Models/ModelSettingsView.swift#L144)与[万象开关](../../../macos/SuzuSettings/Sources/Models/ModelSettingsView.swift#L564)分别控制两条路径。复现实验还要使用白霜、全拼和「混输模式 → 仅大写开头」。词语重排候选数为 10，长句嵌套推理、AI 候选生成、长句异步补刷都开启。没有个性化历史的评测不能代表你已有词库的准确率。

## 第二步　只改七个可见参数

先在「设置 → 状态与诊断」导出原设置。再用「导入设置…」选择下表的一个 JSON，也可以在设置页手填。导入只覆盖列出的七个值。这里的文件不会替换模型、词库、历史、候选映射、外观、快捷键或混输偏好。[导入逻辑](../../../macos/SuzuSettings/Sources/Settings/SettingsBackup.swift#L93)

| 对应档位 | 首位门控 | 短词首位门控 | 名次先验系数 | 前缀稳定性 | 误触纠错 | 整句上限 | 长句上限 |
|---|---:|---:|---:|---:|---|---:|---:|
| [ui 正确拼音](ui.suzu-settings.json) | 0.3 | 0.5 | 0.15 | 0.1 | 关 | 2 | 2 |
| [toggle 日常纠错](toggle.suzu-settings.json) | 0.3 | 0.5 | 0.15 | 0.1 | 开 | 2 | 2 |
| [five 多看候选](five.suzu-settings.json) | 0.3 | 0.5 | 0.15 | 0.1 | 关 | 5 | 5 |
| [large-toggle 多看候选且纠错](large-toggle.suzu-settings.json) | 0.3 | 0.5 | 0.15 | 0.1 | 开 | 5 | 5 |
| [large-max 扩搜排序](large-max.suzu-settings.json) | 0.1 | 0 | 0.3 | 0.1 | 关 | 5 | 5 |
| [large-correct 扩搜排序且纠错](large-correct.suzu-settings.json) | 0.1 | 0 | 0.3 | 0.1 | 开 | 5 | 5 |
| [defaults 这七项的默认值](defaults.suzu-settings.json) | 1.5 | 2.5 | 0.05 | 1.5 | 开 | 2 | 2 |

手填时，「AI 与排序」解锁，修改前四项和「长句候选上限」后保存。「输入功能」内可找到「误触纠错」及「候选显示 → 整句候选上限」。两种上限控制的范围不同。每个都改为 5 才与这里相符。上面的 JSON 只覆盖可见参数，表中带扩搜字样的配置还需要第三步。[可用参数定义](../../../input-core/src/settings/settings_fields.h#L77)

## 第三步　配置额外质量加分、万象或词图

下表说明如何把参数与模型搭配。不要把所有 YAML 都叠加。切换时先还原此前实验添加的字段。左列的名字与报告和数值文件一致。除 `general-ui` 和 `fb-simple` 外，均使用 PG100 和万象。`c20` 系列的 AI 结果限于 2,244 条同题，`large` 系列只有开发或验证阶段的结果。

| 要复现的配置 | 选择上表 JSON | 再合并哪份 YAML |
|---|---|---|
| general-ui | ui，改选综合增强与万象 | 无 |
| ui、toggle、five | 同名 | 无 |
| qa | ui | [仅将 qa 设为 0](qa5.rime_ice.custom.yaml) |
| **qa5** | [five](five.suzu-settings.json) | [仅将 qa 设为 0](qa5.rime_ice.custom.yaml) |
| c20、c20-toggle、c20-five | 分别选 ui、toggle、five | [只改万象搭配惩罚](c20.rime_ice.custom.yaml) |
| c20-high、c20-strict | toggle | [万象及误触门槛 2.5](c20-high.rime_ice.custom.yaml) 或 [万象及门槛 3.5](c20-strict.rime_ice.custom.yaml) |
| c20-qa5 | five | [万象 −20，qa 设为 0](c20-qa5.rime_ice.custom.yaml) |
| c20-prioroff | [large-max](large-max.suzu-settings.json) | [万象 −20，qa 设为 0，保留原词图](c20-qa5.rime_ice.custom.yaml) |
| c20-prior | [large-correct](large-correct.suzu-settings.json) | [万象 −20，qa 设为 0，保留原词图](c20-qa5.rime_ice.custom.yaml) |
| large、large-toggle | 分别选 five、large-toggle | [万象及束宽 4](large.rime_ice.custom.yaml) |
| large-max、large-correct | 分别选 large-max、large-correct | [万象、束宽 4 及质量系数 0](large-max.rime_ice.custom.yaml) |
| fb-simple | 关闭 AI，保留万象，手填前缀稳定性 0，其他原值 | [只改万象搭配惩罚](c20.rime_ice.custom.yaml) |

**注意文件名。** `c20-prioroff` 和 `c20-prior` 借用相同的七项可见设置。两者都只配 `c20-qa5.rime_ice.custom.yaml`。若配 `large-max.rime_ice.custom.yaml`，会额外扩大词图，得到的是另一个实验。

1. 到「状态与诊断 → 打开数据目录」，另存备份原来的 `rime_ice.custom.yaml`。设置应用导出的 JSON 不包含自定义方案文件。要改的是数据目录根部的文件，部署产生的 `build` 目录只供核对。
2. 如果没有这个文件，可用表中选好的那一份 YAML 内容新建。如果已有，保留它的其他设置，把示例中 `patch` 下的键按原缩进并入同一个 `patch`。同名键只留一个值。已有对应的自定义键时记下旧值。如果别处也覆盖同名字段，以编译后方案为准。
3. 在「状态与诊断」点「重新部署」，确认没有部署错误。[入口源码](../../../macos/SuzuSettings/Sources/Settings/StatusView.swift#L82) 可以在数据目录的 `build/rime_ice.schema.yaml` 搜索相关键。例如 c20 只需核对 `grammar` 下的 `collocation_penalty` 为 −20，原本未显式写入的参数可能由引擎补默认值。
4. 以日常短词、常用同音词、有无上文的整句试打。前缀稳定性调低后，输入到一半时较可能更换首选。扩大词图还会延长部分候选出现时间。

**还原**　恢复原来的自定义方案文件，或仅撤销这次加入的字段，然后重新部署。导入第二步另存的个人备份，或使用 [defaults](defaults.suzu-settings.json) 仅恢复上述七项的版本默认值。按需在模型页改回原模型和语法开关。个人备份比 defaults 更能还原原有偏好。

## 已做的检查

同一提交下用 macOS 的 SettingsBackup 和实际核心在临时空目录逐个读入七份 JSON，再读取设置，检查每份七项全部生效、跳过项为零，预置的其他设置与候选映射保持原样。外观读取与写入路径被设为一旦调用测试就失败。另将每份 YAML 合入测试用户目录，在部署后核对字段，输入六条自写示例，核实模型加载状态和原始按键。没有在你的日常用户目录试装。需要实验程序的两个开关另放在[研究目录](../research-code/profiles)，无需为这里的配置修改或编译程序。
