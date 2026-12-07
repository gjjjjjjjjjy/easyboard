---
name: easyboard
description: >
  Design a PCB in 嘉立创EDA专业版 (JLCEDA Pro / EasyEDA Pro) from a user's requirements as a verified closed loop:
  pick real LCSC parts, write a design spec, then let the `easyboard` tool create the project, draw and verify the
  schematic, place parts by fixed rules, route with a fixed script (straight / 45° direct links, ground and stitching
  vias, local power pours, then the editor router), run DRC, and report every step. Use when the user asks to design a
  board, draw a schematic from requirements, select parts on 立创商城, or run the design loop
  (中文触发：我想要一块……的板子、许愿画板、设计一块板、画原理图、器件选型、按需求出原理图和 PCB、跑设计闭环).
  Third-party community project, not an official EasyEDA/JLCEDA product. Works with the bundled easyeda-cli skill (CLI details) and easyeda-schematic-review skill (independent review).
---

# EasyBoard（易板）

> 第三方社区项目，基于嘉立创 EDA 专业版的官方 CLI，非嘉立创官方产品。

你只负责：理解需求、选器件、写设计规格。排布、布线、铺铜、过孔、核对全部由 `easyboard` 的固定脚本完成，
同样的规格得到同样的板子。每一步都用下面的命令，读它打印的几行结果即可；不要自己拼 CLI 或编辑器脚本，
不要整份读取 `steps/*.json`，只在摘要指出失败时看它给出的那一个文件。

## 命令（每步一条）

| 目的 | 命令 | 输出 |
| --- | --- | --- |
| 环境 / 打不开 | `easyboard doctor`，有 ✗ 时 `easyboard doctor --fix` | 逐项检查客户端、环境、连接、窗口；`--fix` 自动启动客户端、新开窗口 |
| 核对料号 | `easyboard parts C8734 C1525 …` | 每个料号一行：型号、封装、基础 / 扩展库 |
| 查引脚号 | `easyboard pins C8734 …` | 每个器件一行：脚号=符号引脚名 |
| 读数据手册 | `easyboard datasheet C8734 [--spec spec.json --ref U1]` | 本地解析手册引脚表（编号、名称、类型、复用功能），与符号的一致率；加 --spec / --ref 把用到的引脚名写入 pinNames；提示「没有可识别的引脚表」时人工核对 |
| 常用电路 | `easyboard circuit list`；`circuit show 名称`；`circuit add spec.json 名称 参数=值 …` | 16 个模板（电源、降压、输入防护、USB-C、RS-485、光耦输入、继电器、传感器、指示灯、按键、复位、晶振、分压等），元件值由程序算并写入规格；输出里的「待办」必须处理 |
| 电源选型 | `easyboard circuit power vin=5 vin_min=4.4 vout=3.3 current_ma=300` | 在低压差稳压器与降压芯片中选，并给出每个候选的理由 |
| 检查规格 | `easyboard lint spec.json` | 错误必须改，建议尽量补 |
| 仿真电源 | `easyboard sim spec.json` | 电压、稳压器余量 / 功耗、LED 电流等几行结果（`build` 也会自动跑） |
| 跑闭环 | `easyboard build spec.json --decide agent` | 每步一行，最后是十几行摘要 |
| 看结果 | `easyboard summary [运行目录] [--board 名]` | 同上摘要；失败时列出关键细节 |
| 看板子现状 | `easyboard boards --project P`、`easyboard inspect --project P --board B` | 板子列表；走线 / 过孔 / 铺铜 / DRC |
| 只看计划 | `easyboard plan spec.json --footprints <运行目录>/steps/NN_pcb_prepare.json --out plan.json` | 离线排布与布线计划 |

## 流程

1. **开始时只问一次**：「运行目标、布线风格、信号线宽要自己决定，还是交给我用默认方案？」
   默认：工程不存在新建工程、存在则新建板子（不动原有内容）；布线 `chamfer45`；信号线 8 mil。
   交给 Agent 用 `--decide agent`；用户自己定则用 `--target new-project|new-board|modify`、`--route-style`、`--signal-width`。
   未给 `--decide` 又缺设置时，`build` 以退出码 6 停止并给出问句。
2. **选器件**：给出候选料号，`parts` 核对（优先基础库，社区伪编号 C99… 不用）。
3. **写规格**：格式见 [references/spec-format.md](references/spec-format.md)。芯片先用 `datasheet` 读手册引脚表（选脚看复用功能），连好网络后用 `datasheet … --spec --ref` 把引脚名写入 `pinNames`；手册读不出时再按手册人工填写
   （程序会和符号逐脚核对，不一致时先查手册，不要改 `pinNames` 迁就符号）。电源网络写 `netProps.<网>.currentMa`（必要时 `voltageV`），
   它决定线宽、稳压器散热铺铜；不要随手写 `pour: true`。用 `blocks` 按功能分组，滤波电容和它的芯片同组。然后 `lint`。
   描述（`project.description`）只是说明，接口线序等事实以 `nets` 为准；lint 报 L13 时按它给出的实际脚序改描述。
4. **跑闭环**：`build`。看最后的摘要：通过就汇报；失败按摘要改规格后重跑。
   - `verify_netlist` 不一致：多半是引脚号写错。
   - `pin_names` 不一致：核对手册与料号。
   - `check_pcb` 规则不通过：用 `pcb.placement` 提示（连接器 `edge`、电容 `near`）。
   - `pcb_route` / `pcb_stitch` 有 DRC：不要手工补线，看摘要列出的违规位置，改规格或排布提示后重跑。
5. **汇报**：工程路径、摘要里的结果（网表一致、直连条数、过孔、DRC）、未解决的问题；提醒用户下单前人工复查关键网络
   （晶振、USB 差分、大电流回路，见 [references/routing-guide.md](references/routing-guide.md) 第 3.5 节）。
   能看图就看运行目录的 `pcb_routed.png`、`schematic.png`；不能看图读 `routing.md`、`schematic_preview.md`。

规则细节（排布、布线、铺铜、过孔）见 [references/layout-rules.md](references/layout-rules.md)，需要时再读。

## 规则

- 原位修改（`--target modify`）须用户同意；不删除、不清空用户工程中的其他内容；只关闭自己打开的编辑器会话。
- `build` 报运行模式不是半离线时（全离线会用过旧的离线器件库，符号和封装出错）：运行 `easyboard doctor --fix` 切到半离线后重试。
- 连不上编辑器、客户端打不开或没有窗口时：运行 `easyboard doctor --fix` 一次，再重试原命令；仍失败就把 doctor 的输出告诉用户并停止。客户端卡死需要重启时，先征得用户同意再运行 `easyboard doctor --restart`（会停止客户端）。
- 提示 PCB 未能加载时，请用户在其他窗口关闭该 PCB 标签页后重试。
- 报 `ENV_BLOCKED`（沙箱或客户端数据目录权限，如 macOS「文稿」权限）时，把提示原样告诉用户并停止，不要反复重试：每次启动编辑器 CLI 都会让客户端弹「文件权限不足」。需要用户让命令在沙箱外运行，或按提示放行数据目录权限。
- 不编造料号、引脚号或测试结果；拿不准的参数标为待确认。
- 独立审查（可选）：easyeda-schematic-review skill。
