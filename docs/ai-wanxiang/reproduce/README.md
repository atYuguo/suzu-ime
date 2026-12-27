# 查询已经保存的数值

[主报告](../../ai-wanxiang.md) · [执行状态](../status.md) · [归档下载](../evidence.zip) · [归档校验值](../evidence.sha256)

压缩包内部的 `observed/results/` 存放第二轮的匿名逐题分数和实验元数据。`observed/cases/` 只存题号及分组信息，`observed/summary/` 存汇总表。`first/` 包含第一轮汇总、逐题命中名次和相应脚本。没有模型、词典二进制文件、正文、按键串、上文或真实候选文字。旧计划中没有完成的运行不产生分数。

可直接阅读[汇总结果](../results.md)。若要按自定的词组、短句和长句占比查看命中率，解压后进入包内 `reproduce` 目录。以下命令只读取已有 CSV，使用 Python 标准库，不会加载模型或回放输入法。

```sh
python3 scripts/compare.py --part test test-general test-general-ui test-ui test-toggle test-qa5
python3 scripts/compare.py --part test --weight 2 6 2
python3 scripts/compare.py --part test --style full --domain chat --context yes
python3 scripts/compare.py --part partial --weight 761 757 726 test-qa5 partial-c20-qa5 partial-c20-prioroff
```

首个代号是改对与改错的参照。默认权重为三类等权，末行显式按共同完成的各类条数加权，与[结果表](../results.md)一致。`--csv` 另外显示按实际条数直接合计的 `sample_top1` 和 `sample_top5`。部分数据中，完整配置的逐题文件仍保留全部 3,600 条，需通过 `cases/partial.csv` 的 `uid` 选取交集。

| 字段 | 含义 |
|---|---|
| uid | 匿名题号。跨表按此字段连接，避免直接拼行号 |
| dim、length | W、S、L 和目标字数 |
| domain、style | 网页或聊天，全拼、末字缩写、中间缩写、全首字母 |
| ctx_n、end_han | 给定左文的汉字数、末字符是否为汉字 |
| cluster、source | 匿名来源簇和文档标识 |
| at | 与目标完全相等的首个候选名次，1 为首选，0 表示未进前五 |
| dist、headlen | 首选编辑距离与首选长度 |
| complete、state | 按键是否完整，末键 AI 状态。无模型为 1，就绪为 3，忙碌为 5 |
| ms、at200、dist200 | 时限预检的末键处理时间、约 200 毫秒后的名次与编辑距离 |
| 同名 JSON | 模型、语法开关、参数和运行方式。部分原始计数含预热，主报告按计分行统计 |

`reproduce/scripts/` 中保留了当时的研究代码。`stats.py` 是配对计算方法，`archive_records.py` 是中断时的日志提取过程。后者依赖未发布的过程日志。包中的历史执行步骤供查阅，既有数值汇总无需执行这些步骤。原始研究设计文件及其摘要亦保留在包中。
