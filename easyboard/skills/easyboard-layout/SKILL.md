---
name: easyboard-layout
description: 在嘉立创 EDA 专业版单独布局、摆放器件、调整板框或重排已有 PCB，保留原理图并电气评审。
---

# PCB 布局

按[共用流程](../easyboard/references/iteration.md)复用原板，核对网表和电气影响。保留原理图。按机械边界、装配操作和关键回路自主[放置](../easyboard/references/placement-flow.md)，换料重读封装。结合实际叠层试走最受限的信号，同时给供电、去耦和回流留空间。

`easyboard build spec.json --stage layout --decide agent`

固定板框用原生编辑移动器件，保留轮廓、缺口、孔位及锁定对象。允许清除旧板框、布线、过孔、覆铜及手工内容时，才用 `--relayout` 重建。按[实际封装](../easyboard/references/physical-review.md#接插件装配)复核料号、位号、朝向、干涉、插拔、去耦和晶振。由[PCB 评审](../easyboard/references/design-review.md#根据改动派遣)独立查关键回路能否出线。调整后复查受影响器件和通道。交付尺寸、布局预览和待布线项。
