---
name: easyboard
description: 在嘉立创 EDA 专业版设计或修改整板，选型、原理图、仿真、PCB、评审与制造文件核对。适用于许愿画板、原板迭代和离线试排。
---

# EasyBoard · 硬件全流程 Agent

第三方社区工具。只做一个阶段时直接用[原理图](../easyboard-schematic/SKILL.md)、[布局](../easyboard-layout/SKILL.md)或[布线](../easyboard-route/SKILL.md)。查[命令](references/commands.md)、[故障](references/recovery.md)或[器件与板卡资料](references/hardware/index.md)时只读相关段落。

按需求、器件手册和制造条件自主设计，优先复用嘉立创已有能力。电源工作点可用[独立 ngspice 或嘉立创扩展](references/commands.md#电源仿真)。按[共用流程](references/iteration.md)复用工程。新板或电气改版先独立预审。产物交[独立评审](references/design-review.md#根据改动派遣)，按证据修正并复测受影响项。

1. 由工况推导[电路](references/circuit-design.md)，核对引脚、启动、编程、供电和同时负载。[规格](references/spec-format.md)用 `easyboard lint spec.json` 检查。市电、隔离和高功率先明确安规。
2. 原理图按功能分框，自主分页。按实物、操作空间和关键回路[布局](references/placement-flow.md)。离线试排可用 `easyboard plan` 比较候选。
3. 布局时并行规划供电回路、信号通道和参考地。先保关键信号，再处理普通信号与供电，按实铜反馈调布局或路径。差分先评估[嘉立创原生成对布线](references/native-routing.md)，按需[同层补长](references/physical-review.md#总线配长)，复核去耦、晶振、差分间距、换层、时序、载流与回流。交付前核对同版网表、装配、实铜、DRC、仿真覆盖和下单包，标明待核项。
