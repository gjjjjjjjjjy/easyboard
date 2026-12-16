---
name: easyboard-route
description: 在嘉立创 EDA 专业版中单独走线、重布、铺铜和检查实铜。支持已有 PCB、原生工程和 EasyBoard 规格，保留板框、原理图和器件位置。
---

# PCB 布线

按[共用流程](../easyboard/references/iteration.md)在授权范围内操作，独立电气预审和产物复审。保留原理图、板框、器件坐标、角度和装配面。重布前确认可替换的走线、过孔、覆铜和手工对象。

- 有同版规格可用 `easyboard build spec.json --stage route --decide agent`。此命令会删除旧覆铜并按规划重建。需保留原区边界时用原生局部编辑。
- 原生工程从同版原理图、PCB 和叠层取证。清线前用[分区脚本](../easyboard/scripts/native_pours.py)读取原版，记录供电分支、参考面与禁区。重布后运行 `python3 native_pours.py 原版.epro2 重布版.epro2`，逐项查替代路径。

按实板叠层与约束自选[布线方法](../easyboard/references/routing-guide.md)，自动方案仅供参考。可用宽线、局部铜或跨层连接，按回流与阻抗逐面选铺地范围或留空。各方案按[专项复核](../easyboard/references/physical-review.md)查实铜、铜颈、压降、过孔、晶振、差分整链与参考面，USB-C 查两种插向。少转角，复查直角和短台阶。报告 DRC、飞线、实测线宽线距、仿真范围和待核项。上游问题带证据回报，交付止于布线。
