---
name: easyboard-route
description: 在嘉立创 EDA 专业版中按已有布局单独走线、重布、铺铜和检查实际铜线，保留原理图、板框和器件位置并电气评审。
---

# PCB 布线

按[共用流程](../easyboard/references/iteration.md)复用工程，每轮独立电气预审和产物复审。上游缺陷带证据回报。

读取同版 spec.json、原理图和已布局 PCB。核对板名、叠层、焊盘网络、原有走线和需保留的对象。重布会替换信号线、相关过孔和铺铜，先确认修改范围。按 [布线指南](../easyboard/references/routing-guide.md) 从接口、芯片和手册识别差分对、时钟、晶振与大电流路径，先安排关键通道和功能分区。实铺、禁区与测量窗口分别核对。

```sh
easyboard build spec.json --stage route --decide agent
```

按 [专项复核](../easyboard/references/physical-review.md) 从最终铜线复量 USB 两种插向整链、差分参考面和换层回流、晶振与载流回路，检查短台阶和直角。报告 DRC、未连接、实际线宽线距、测量范围和仿真覆盖。位置或连线需要改变时列出上游问题。保持布局和原理图原样，到布线结束。
