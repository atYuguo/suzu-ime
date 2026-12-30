# Suzu 与万象研究资料

**[先读主报告](../ai-wanxiang.md)**　正确拼音、三类输入等权时，PG100 ＋ 万象的 `qa5` 为完整样本中的推荐设置。更常用短句时可选「综合增强」配 `ui`。测试已停止，资料截至 2026 年 12 月 27 日 02:36（中国标准时间）。

## 按用途查阅

| 需要了解 | 资料 |
|---|---|
| 如何配置、备份和恢复 | 开启「中文优先」 · [Windows](../../windows/README.md#中文优先) · [macOS](../../macos/README.md#中文优先) · [旧版手动配置及其他方案](profiles/README.md) |
| 看所有分数、误差与习惯差异 | [完整与部分结果表](results.md) · [无 AI 对照](fallback.md) |
| 确认某项有没有测完 | [截止说明](status.md) · [逐项清单](execution.csv) · [实际结果索引](observed/summary/trials.json) |
| 理解语料、模型与指标 | [方法和来源](methods.md) · [固定模型版本与校验值](first/pleroma.json) |
| 查最早的简拼与技术词探索 | [第一轮报告](first-round.md) · [回放汇总](first/replay.csv) · [406 种固定候选权重](first/weights.csv) |
| 查第二轮选型过程 | [开发筛选](development.md) · [600 条验证](validation.md) · [时限预检与参数代号](freeze.md) |
| 了解按键决定扩搜与拼写保护 | [工程实验](routing.md) · [隔离副本补丁](research-code/abbrev-search.patch) |
| 查逐题数值、研究代码和依赖版本 | [归档](evidence.zip) · [校验值](evidence.sha256) · [逐题数据使用说明](reproduce/README.md) |

## 主要统计表

`test` 为完整主测试，`partial` 为中断批次共同完成的 2,244 条输入。两者分别比较。筛选 `segment=all`、`group=all` 得到总体数值，`W`、`S`、`L` 分别代表词组、短句和长句。按 `tag` 与 [freeze.json](freeze.json) 中的配置代号对应，去掉 `test-` 或 `partial-` 前缀即可。

| 指标 | 完整 3,600 条 | 共同完成 2,244 条 |
|---|---|---|
| 首选、前五、编辑距离、分组 | [完整指标](observed/summary/test-metrics.csv) | [同题指标](observed/summary/partial-metrics.csv) |
| 改对、改错、净差与区间 | [完整配对](observed/summary/test-paired.csv) | [同题配对](observed/summary/partial-paired.csv) |
| 各指标的区间 | [完整区间](observed/summary/test-intervals.csv) | [同题区间](observed/summary/partial-intervals.csv) |
| 输入习惯与分组差异 | [完整分组](observed/summary/test-effects.csv) | [同题分组](observed/summary/partial-effects.csv) |
| 首选长度和错误分布 | [完整误差](observed/summary/test-errors.csv) | [同题误差](observed/summary/partial-errors.csv) |

另有[补充配对](observed/summary/companion-paired.csv)、[三类权重换算](observed/summary/test-weight.csv)、[候选来源](observed/summary/test-paths.csv)、[按键前缀](observed/summary/test-prefix.csv)、[读音与词表覆盖](observed/summary/test-audit.csv)和[同题输入变体](observed/summary/paired-ways.csv)。统计细分与外部补充样本见[结果表](results.md)。

## 原始研究设计

这些文档保留停止前的设计，实际覆盖以[执行状态](status.md)为准。

- [预先方案](protocol.md)、[对照设计](controls.md)、[分析与选型原则](analysis-plan.md)、[补充工程约定](checks.md)。
- [无 AI 方案冻结](fb-freeze.md)、[正式回放冻结](freeze.md)、[原始参数](freeze.json)及[摘要](freeze.sha256)。
- [新来源复核登记](replication-plan.md)、[参数清单](replication-set.json)及[摘要](replication-set.sha256)。此组没有回放分数。

研究材料保存在本目录，主报告位于上一级。压缩包用于保留数量较多的脱敏数据和研究脚本。导航页、报告、主要汇总表与配置文件可直接阅读，无需解压或运行程序。
