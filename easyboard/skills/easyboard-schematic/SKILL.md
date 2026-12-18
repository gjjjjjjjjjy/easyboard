---
name: easyboard-schematic
description: 在嘉立创 EDA 专业版单独设计、绘制或修改原理图，选型并电气评审。
---

# 设计原理图

按[共用流程](../easyboard/references/iteration.md)定位工程并做电气评审。按工况[选型与核脚](../easyboard/references/circuit-design.md)，在[规格](../easyboard/references/spec-format.md)中连线，声明有意悬空的脚。多功能电路用 `blocks` 分区画框，自主分页，可用 `blocks[].sheet` 命名。

`easyboard build spec.json --stage schematic --decide agent`

新工程配套建立空 PCB，把实际板名写回 `project.board`。已有工程沿用位号和图页，保留 PCB、叠层与下单文件。逐页核对方向、跨页连接、警告和实读网表。用[电源仿真](../easyboard/references/commands.md#电源仿真)核对所列工况。交付图页、规格、电气结论与待同步项。
