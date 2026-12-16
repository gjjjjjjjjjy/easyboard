---
name: easyboard
description: 在嘉立创 EDA 专业版设计或修改整板，立创选型、原理图、仿真、PCB、评审与制造文件核对。适用于许愿画板、原板迭代和离线试排。
---

# EasyBoard · 硬件全流程 Agent

第三方社区工具。按当前任务取证，已有同版结果直接复用。单阶段见[原理图](../easyboard-schematic/SKILL.md)、[布局](../easyboard-layout/SKILL.md)、[布线](../easyboard-route/SKILL.md)。单查[命令](references/commands.md)或[故障](references/recovery.md)只读相关段落。

- **只读试排**　`easyboard plan spec.json --footprints "$run"/steps/*_pcb_prepare.json --explore 可动位号 --rsi 3`。差分试排可选，自拟草案用 `--compare`。看实际变化和未解项，勿把计划当实铜。
- **原板**　`easyboard review "$run" --brief` 定位 PCB 和上次结果。复量实铜加 `--recheck-copper`。保留已过回路，原位 `--target modify`。重排前确认清除范围。
- **新板**　明确工况、接口与机械约束。仅首次 `--target new-project`，另建板或换层先获同意。

设计写入遵循[共用流程](references/iteration.md)，独立电气预审和写后复审。按影响范围选读，目标完成即停。

1. [电路](references/circuit-design.md)与[规格](references/spec-format.md)核对引脚、首次编程、供电、同时满载和启动。原理图按功能分框，分页自定。运行 `easyboard lint spec.json`。
2. [布局](references/placement-flow.md)按[规则](references/layout-rules.md)核对实体间距、插拔、去耦和关键通道。换料重取封装。
3. [走线](references/routing-guide.md)按实际叠层处理差分、晶振和回流，判断外层是否需要铺地。供电按支路选走线或铺铜，核实压降、温升、铜颈、晶振净空与负载地。少转角，消除直角和短台阶。
4. [验收](references/physical-review.md)查两种插向整链、参考面和换层，要求单点时在 Gerber 副本虚切复量。复核同版网表、DRC、仿真覆盖与下单包，报告未测项。

器件手册、立创多层案例与工艺见[硬件索引](references/hardware/index.md)，按主题和条目号取用。市电、隔离和高功率先明确安规要求。
