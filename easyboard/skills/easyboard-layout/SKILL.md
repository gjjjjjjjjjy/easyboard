---
name: easyboard-layout
description: 在嘉立创 EDA 专业版中单独做 PCB 布局、摆放器件、调整板框或重排已有 PCB，保留原理图并电气评审。
---

# PCB 布局

从同版 spec.json 和现有原理图取得板名、器件与网络。按 [布局规则](../easyboard/references/layout-rules.md) 确定机械边界、插拔空间、关键回路和分区，先离线比较候选。原有板框或器件需要重排时，向用户说明将清除旧板框、布线、过孔、覆铜以及其中的手工内容，取得授权后才追加 `--relayout`。

## 每轮执行

1. 读取 [EasyBoard 共用说明](../easyboard/SKILL.md) 的环境、工程复用和设计规则，只执行本入口的阶段。已有工程使用 `project.name` 和 `project.board` 定位原板，重试始终复用原工程。缺输入时先说明缺哪一份资料。
2. 运行 `easyboard review --spec spec.json --read-symbols`，按 [独立设计评审](../easyboard/references/design-review.md) 派遣只读电气角色，从原始需求和手册独立复算供电、引脚与关键路径。
3. 运行 `easyboard build spec.json --stage layout --decide agent`。上游需要改变时列出证据，只改用户指定的阶段。
4. 运行 `easyboard review <本次运行目录> --spec spec.json`，让电气角色复审同版实读网表、降额、仿真与本阶段产物。按评审表追加相关角色。`review` 用于整理证据。宿主缺少子 Agent 时逐项自查并标记“待独立评审”。仿真失败、缺模型和未覆盖工况分别列出。

核对同步后的位号和料号、实读位置、板框、极性、相邻接插件实体和操作空间、晶振与负载电容、去耦与电源回路。按 [专项复核](../easyboard/references/physical-review.md) 记录可检查项。交付尺寸、布局预览、约束和待布线清单。保持原理图原样，到布局结束。 单阶段不自动发版。
