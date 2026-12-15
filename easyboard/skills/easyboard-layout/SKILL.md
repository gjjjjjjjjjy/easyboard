---
name: easyboard-layout
description: 在嘉立创 EDA 专业版中单独做 PCB 布局、摆放器件、调整板框或重排已有 PCB，保留原理图并电气评审。
---

# PCB 布局

按[共用流程](../easyboard/references/iteration.md)复用工程，每轮独立电气预审和产物复审。上游缺陷带证据回报。

从同版 spec.json 和现有原理图取得板名、器件与网络。按 [布局规则](../easyboard/references/layout-rules.md) 确定机械边界、插拔空间、关键回路和分区，换料后重读封装，按[放置流程](../easyboard/references/placement-flow.md)离线比较候选。原有板框或器件需要重排时，向用户说明将清除旧板框、布线、过孔、覆铜以及其中的手工内容，取得授权后才追加 `--relayout`。

```sh
easyboard build spec.json --stage layout --decide agent
```

核对同步后的位号和料号、实读位置、板框、极性、相邻接插件实体和操作空间、晶振与负载电容、去耦与电源回路。按 [专项复核](../easyboard/references/physical-review.md) 记录可检查项。交付尺寸、布局预览、约束和待布线清单。保持原理图原样，到布局结束。
