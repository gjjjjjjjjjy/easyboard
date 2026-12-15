---
name: easyboard-schematic
description: 在嘉立创 EDA 专业版中单独设计、绘制或修改原理图，选型并电气评审。用户只要求原理图或只改电路时使用。
---

# 设计原理图

按[共用流程](../easyboard/references/iteration.md)复用工程，每轮独立电气预审和产物复审。上游缺陷带证据回报。

从需求列出供电、负载、接口与工作状态。按 [规格格式](../easyboard/references/spec-format.md) 选型、核脚、写网络和明确允许悬空的引脚，多功能电路用 `blocks` 分区画框。自行决定每页讲什么、放哪些框，可用 `blocks[].sheet` 指定页名。新工程使用明确的工程名，已有工程定位原板，沿用图页和位号。

```sh
easyboard build spec.json --stage schematic --decide agent
```

新工程由编辑器配套建立空 PCB 文档。新建后用本次报告中实际板名填写 `project.board`，供后续原位调用。已有工程只更新原理图。逐页检查连线、网络名、方向、跨页接口和警告。交付图页、规格、工程与板名、网表和电气结论，区分直流工作点与同时满载。保持 PCB、叠层和下单文件原样，明确标出哪些变化尚待同步。
