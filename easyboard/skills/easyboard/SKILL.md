---
name: easyboard
description: 在嘉立创 EDA 专业版（JLCEDA / EasyEDA Pro）中从需求设计或改进整板，立创选型、原理图、电源仿真、PCB 布局布线、独立评审和制造文件核对。适用于许愿画板和器件选型。
---

# EasyBoard 硬件全流程 Agent

第三方社区工具。单阶段入口见 [原理图](../easyboard-schematic/SKILL.md)、[布局](../easyboard-layout/SKILL.md)、[布线](../easyboard-route/SKILL.md)。单查器件或故障按需读[命令](references/commands.md)。

## 先选本轮任务

按[共用流程](references/iteration.md)独立电气预审、实板复审。只读本轮相关章节，允许自动、混合或原生方案。

**原板修改**　先用 `easyboard review "$run" --brief` 确认 PCB、故障和已过回路。只补缺失证据或改有关联的器件和网络。离线比较后选命令，见[原板迭代](references/iteration.md)。同因重复先查读回值。完成本轮目标就停。

**新板**　从需求提取工况、接口、机械边界和可验证结果。全新工程只建一次 `--target new-project`，同工程获准另留候选或换层数才用 `--target new-board`。

## 按改动查规则

- [电气](references/circuit-design.md)　按[规格](references/spec-format.md)写 `spec.json`，从首次编程、复位、各模式推导端点，核对手册、封装、极性、复用和 `noConnect`。从电源入口核算同时负载、外供、启动、压降、温升和反灌。运行 `easyboard lint spec.json`。
- [布局](references/placement-flow.md)　按[规则](references/layout-rules.md)预留关键通道，比较外形间距、插拔和紧凑度。换料重取外形。`edge` 约束板边，`near` 指相连端点，`atMm` 用于机械和关键位置。
- [布线](references/routing-guide.md)　差分、时钟、大电流与回流优先。按叠层分段设 `differentialPairs`，多焊盘用 `path`。电源按功能选 `pourGroups` 或核实载流压降。晶振短线可用 `topOnly`，按手册实画外层禁铺用 `noPour` 加 `write:true`。减少转角，45° 过渡，消除直角和短台阶。
- [验收](references/physical-review.md)　读回位置、装配、各层实铺，核 USB 两插向整链、参考与换层、晶振及负载电容回流。要求单点时在 Gerber 副本虚切复量。核对同版网表、DRC、仿真覆盖和 Gerber、BOM、坐标、IPC 来源。交付工程、尺寸、器件数、过孔、隐藏位号和未测项。

## 硬件知识

按[索引](references/hardware/index.md)和条目号定位依据。资料可按主题直接查，采用当前器件手册和生产叠层。市电、隔离和高功率先确认认证与安规目标。

- 立创开发板　[目录](references/hardware/lckfb-project-catalog.md) · [参考电路](references/hardware/lckfb-reference-designs.md) · [多层案例](references/hardware/lckfb-multilayer-cases.md)
- 器件与电路　[手册](references/hardware/datasheet-reading.md) · [选型](references/hardware/components.md) · [电源](references/hardware/power-conversion.md) · [电池](references/hardware/battery.md) · [热设计](references/hardware/thermal.md)
- 功能模块　[MCU](references/hardware/iot-board.md) · [接口](references/hardware/connectors.md) · [工业](references/hardware/field-io.md) · [模拟](references/hardware/analog.md) · [驱动](references/hardware/motor-drive.md)
- PCB 与验证　[叠层](references/hardware/multilayer.md) · [高速](references/hardware/signal-integrity.md) · [测量](references/hardware/layout-and-measurement.md) · [EMC](references/hardware/emc-safety.md) · [制造](references/hardware/manufacturing.md) · [量产](references/hardware/validation.md)
