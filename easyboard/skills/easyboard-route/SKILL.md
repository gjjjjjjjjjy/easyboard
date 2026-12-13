---
name: easyboard-route
description: 在嘉立创 EDA 专业版中按已有布局单独走线、重布、铺铜和检查实际铜线，保留原理图、板框和器件位置并电气评审。
---

# PCB 布线

读取同版 spec.json、原理图和已布局 PCB。核对板名、叠层、焊盘网络、原有走线和需保留的对象。重布会替换信号线、相关过孔和铺铜，先确认修改范围。按 [布线指南](../easyboard/references/routing-guide.md) 从接口、芯片和手册识别差分对、时钟、晶振与大电流路径，先安排关键通道。

## 每轮执行

1. 读取 [EasyBoard 共用说明](../easyboard/SKILL.md) 的环境、工程复用和设计规则，只执行本入口的阶段。已有工程使用 `project.name` 和 `project.board` 定位原板，重试始终复用原工程。缺输入时先说明缺哪一份资料。
2. 运行 `easyboard review --spec spec.json --read-symbols`，按 [独立设计评审](../easyboard/references/design-review.md) 派遣只读电气角色，从原始需求和手册独立复算供电、引脚与关键路径。
3. 运行 `easyboard build spec.json --stage route --decide agent`。上游需要改变时列出证据，只改用户指定的阶段。
4. 运行 `easyboard review <本次运行目录> --spec spec.json`，让电气角色复审同版实读网表、降额、仿真与本阶段产物。按评审表追加相关角色。`review` 用于整理证据。宿主缺少子 Agent 时逐项自查并标记“待独立评审”。仿真失败、缺模型和未覆盖工况分别列出。

按 [专项复核](../easyboard/references/physical-review.md) 从最终铜线复量 USB 两种插向整链、差分参考面和换层回流、晶振与载流回路，检查短台阶和直角。报告 DRC、未连接、实际线宽线距、测量范围和仿真覆盖。位置或连线需要改变时列出上游问题。保持布局和原理图原样，到布线结束。 单阶段不自动发版。
