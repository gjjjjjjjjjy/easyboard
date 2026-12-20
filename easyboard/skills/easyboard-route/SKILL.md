---
name: easyboard-route
description: 在嘉立创 EDA 专业版单独布线、重布、差分走线、铺铜或核对实铜。支持已有 PCB 和 EasyBoard 规格。保留原理图、板框和器件布局。
---

# PCB 布线

按[共用流程](../easyboard/references/iteration.md)核对原板和电气影响。保留原理图、板框、器件坐标、朝向和安装面。清线前确认允许替换的走线、过孔、覆铜和手工对象，记录供电分区、参考面与禁区。

布线前先评估[嘉立创原生能力](../easyboard/references/native-routing.md)，从零重布也优先复用。从电源入口追到负载，按共用电流、压降和空间选择加宽主干、局部铜区或平面。按实际叠层为受限总线预留通道、回流和调长空间。差分逐段选择原生成对布线、预布或自主路径。

- 已有 PCB 用 `easyboard inspect` 读回配对与规则。局部改线或保留分区边界用原生编辑。
- 已有同版规格且允许整板重布信号、重建覆铜时用 `easyboard build spec.json --stage route --decide agent`。支持的 USB 2.0 段可选 `router: "native"`。

自主选择[走线与铺铜](../easyboard/references/routing-guide.md)。少转角，避免串联直角和短台阶。[同层补长](../easyboard/references/physical-review.md#总线配长)，过孔用于连接与回流。重铺后让[PCB 评审](../easyboard/references/design-review.md#根据改动派遣)从实铜独立查供电、回流和邻网。原生板运行 [native_pours.py](../easyboard/scripts/native_pours.py) 查分区和线宽。[改线复测](../easyboard/references/physical-review.md)覆盖原问题与邻网。交付实际布线方式、DRC、飞线、关键量测与待核项。
