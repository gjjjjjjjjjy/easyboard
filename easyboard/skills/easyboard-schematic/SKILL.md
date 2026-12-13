---
name: easyboard-schematic
description: 在嘉立创 EDA 专业版中单独设计、绘制或修改原理图，选型并电气评审。用户只要求原理图或只改电路时使用。
---

# 设计原理图

从需求列出供电、负载、接口与工作状态。按 [规格格式](../easyboard/references/spec-format.md) 选型、核脚、写网络和明确允许悬空的引脚，按信号路径分区。新工程使用明确的工程名，已有工程定位原板，沿用图页和位号。

## 每轮执行

1. 读取 [EasyBoard 共用说明](../easyboard/SKILL.md) 的环境、工程复用和设计规则，只执行本入口的阶段。已有工程使用 `project.name` 和 `project.board` 定位原板，重试始终复用原工程。缺输入时先说明缺哪一份资料。
2. 运行 `easyboard review --spec spec.json --read-symbols`，按 [独立设计评审](../easyboard/references/design-review.md) 派遣只读电气角色，从原始需求和手册独立复算供电、引脚与关键路径。
3. 运行 `easyboard build spec.json --stage schematic --decide agent`。上游需要改变时列出证据，只改用户指定的阶段。
4. 运行 `easyboard review <本次运行目录> --spec spec.json`，让电气角色复审同版实读网表、降额、仿真与本阶段产物。按评审表追加相关角色。`review` 用于整理证据。宿主缺少子 Agent 时逐项自查并标记“待独立评审”。仿真失败、缺模型和未覆盖工况分别列出。

新工程由编辑器配套建立空 PCB 文档。新建后用本次报告中实际板名填写 `project.board`，供后续原位调用。已有工程只更新原理图。逐页检查连线、网络名、方向、跨页接口和警告。交付图页、规格、工程与板名、网表和电气结论。保持 PCB、叠层和下单文件原样，明确标出哪些变化尚待同步。 单阶段不自动发版。
