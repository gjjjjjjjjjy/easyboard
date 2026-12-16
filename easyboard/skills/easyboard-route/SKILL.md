---
name: easyboard-route
description: 在嘉立创 EDA 专业版单独布线、重布、铺铜或核对实铜。支持已有 PCB 和 EasyBoard 规格。保留原理图、板框和器件布局。
---

# PCB 布线

按[共用流程](../easyboard/references/iteration.md)在原板修改并核对电气影响。保留原理图、板框、器件坐标、朝向和安装面。核对允许替换的铜线、过孔、覆铜及手工对象。

- 局部改线或保留原分区边界用原生编辑。清线前记录供电分区、参考面与禁区，重铺后可用[分区对照](../easyboard/scripts/native_pours.py)核对替代路径。
- 同版规格可用 `easyboard build spec.json --stage route --decide agent`，会重建覆铜。

按叠层和关键回路自选[走线与铺铜](../easyboard/references/routing-guide.md)。少转角，避免串联直角和短台阶。[同层补长](../easyboard/references/physical-review.md#总线配长)，过孔用于连接与回流。改线重铺后查[实铜回流与串扰](../easyboard/references/physical-review.md)，交付走线、DRC、飞线、关键量测与待核项。
