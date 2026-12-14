---
name: easyboard
description: >
  Design a PCB in 嘉立创EDA专业版 (JLCEDA Pro / EasyEDA Pro) from a user's requirements as a verified closed loop:
  pick real LCSC parts, write a design spec, then let the `easyboard` tool create the project, draw and verify the
  schematic, choose automated, hybrid or native layout and routing,
  measure critical paths on the resulting copper, run DRC and independently review the result with subagents.
  Use when the user asks to design a complete board, select parts on 立创商城,
  or run the design loop
  (中文触发：我想要一块……的板子、许愿画板、设计一块板、器件选型、按需求出原理图和 PCB、跑设计闭环).
  Third-party community project, not an official EasyEDA/JLCEDA product. Works with the bundled easyeda-cli skill (CLI details) and easyeda-schematic-review skill (schematic review tooling).
---

# EasyBoard（易板）

**恢复工作时先读这里。** 在原工程定位最近一次构建目录，用 `easyboard review "$run" --brief` 查看未修项、复测和当前覆盖。用 `--page 2` 等读完剩余页。构建后同目录的 `handoff.md` 保存全页清单。首轮从用户目标开始。

**先解决电气根因。** 依次核实首次烧录、复位、供电反灌和所有同时满载工况，再处理装配、功能分区、禁区、关键线，最后重跑整板。已确认缺少的必需结构要补画并读回，只有证据缺失时先补测。保留原问题编号和证据，重开同一项仅用于发现新反例。按[设计与复测顺序](references/placement-flow.md)只做用户指定阶段。

1. 每发现一个电气或装配问题立即执行 `easyboard review "$run" --finding KEY "位置、失败条件、预期和复测方法" --brief`。主 Agent 统一记录，交接或压缩上下文前重新读取。没有运行目录时先把问题随规格保存，取得 PCB 编号后转入评审记录。
2. 一次解决一个根因。同类冲突连续出现时先离线比较新的分组、方向或通道，再写回原板。可直接采用更有效的自定义方法。规格仅写有依据的布局约束，默认让程序配对去耦，`near` 只填写已核实的 位号.脚号。每轮保护已通过的路径，复测受影响部分。
3. 用 `easyboard review "$run" --spec spec.json --resolve KEY "本版证据路径、实测值、判据" --brief` 登记已复测项。缺证据时保留待核。改版后按同一条件复核。原生 DRC、专项、仿真、装配和下单包各报实际覆盖。


先按用户选择确定操作范围。只做单阶段时读取对应入口并在该阶段结束，后续整板步骤仅供参考。用户只说设计板子时执行整板流程。

| 用户要做的事 | Skill | build 参数 |
| --- | --- | --- |
| 设计板子 | `easyboard` | `--stage board`（默认） |
| 只画或修改原理图 | [easyboard-schematic](../easyboard-schematic/SKILL.md) | `--stage schematic` |
| 只放置器件和确定板框 | [easyboard-layout](../easyboard-layout/SKILL.md) | `--stage layout` |
| 沿用现有布局布线 | [easyboard-route](../easyboard-route/SKILL.md) | `--stage route` |

四个入口每轮都做电气预审和产物复审。根据操作范围追加 PCB、验证角色。阶段完成只说明该阶段的工作范围，电气结论和发版状态分别列出。

> 第三方社区项目，基于嘉立创 EDA 专业版的官方 CLI，非嘉立创官方产品。

你负责理解需求、设计电路、选型、写规格，并用需求和器件资料核对电气设计。`easyboard` 按规格绘图、排布布线、回读和检查。
**方案由设计者选择。** 常规任务从下表的自动方案开始。也可直接规划功能分区、指定局部几何、写原生 EDA 脚本或采用混合布线。按实际回路和操作空间选择方法，无需先失败。保留用户约束、目标工程、工艺要求和独立复审。用相同工况、实际铜线和装配证据比较方案。

**每轮从可用性反推。** 从空白芯片首次编程、复位、正常工作、满载和断电逐项推演。按完整型号的编程章节核对每个信号的专用脚、复用脚、线序、复位时的驱动冲突和配接件。逐端比较真实网表。普通总线的功能名与编程信号同名时也做这一步。

**交接未决项。** 接手先运行 `easyboard review 运行目录 --spec spec.json`，读最新原件与历史评审。PCB 角色独立列出每颗振荡器、每段高速链和电源去回路径。主 Agent 将确认的问题和待证事项用 `--finding 编号 "故障与位置"` 记入本轮，每轮重读。修复后用 `--resolve 编号 "本版原件路径、量值与依据"` 记录复测，保留结论及范围。流程完成、专项待核、设计已验证分别汇报。

**整板先查实物和关键回路。** 新设计先规划，复审已有板先用 [专项复核](references/physical-review.md) 和 `scripts/review_paths.py` 读原始产物。按接口、芯片和电源树分别列 USB 差分整链、每颗晶振的反馈与回流、大电流去回路径。逐个检查所有器件的外壳干涉和操作空间。用同面封装第 48 层的完整外形交叉核对，机械图补全缺失外形。各自报告覆盖数量、相交位号、装配间隙和未核对象。对照最终铜层和丝印量出关键位置，修复后逐项复测。

**自主迭代。** 先把用户的动作翻译成能在工程或实物上核对的结果。评审从原始需求和最终产物独立复算。出现反例时，按[失败后的迭代与交接](references/design-review.md#失败后的迭代与交接)改版，并在同一条件下重试。电气功能、装配、外形和视觉可读性分别说明；必须实测的性能保留到样机。

**换料或复跑时，拿用户原话做一次反例。** 例如「另接 5 V，两口同时各供 500 mA」，就用外部 5.0 V 和两只同时接入的负载核对插口以及芯片引脚。提高到 5.2 V 得到的结果单独记录；5.0 V 未通过就继续改设计。换主控时一起核对它与外围是否配套，例如用新主控允许的晶振 ESR 和内部负载电容，对照实际晶振及实装电容。[高速接口与时钟的配套实例](references/hardware/signal-integrity.md)

## 命令（每步一条）

| 目的 | 命令 | 输出 |
| --- | --- | --- |
| 环境 / 打不开 | `easyboard doctor`，有 ✗ 时 `easyboard doctor --fix` | 逐项检查客户端、环境、连接、窗口；`--fix` 自动启动客户端、新开窗口 |
| 常用器件 | `easyboard common`；`common R 4.7k`、`common C 10u --min-v 16`、`common TVS --min-v 24`、`common --text SS34` | 已核对的通用器件表（1000 个：E24 电阻、电容、二极管、TVS / ESD、MOS、三极管、晶振、磁珠、保险丝、连接器、运放、接口芯片等），基础库在前，8 脚以内显示符号脚序；被动器件先查这里，表里没有再用 `parts` 核对 |
| 工艺取值 | `easyboard fab [2|4|6|8]` | 嘉立创两层 / 四层 / 六层 / 八层：编辑器 DRC 规则（设计以它为准）、官网加工能力、EasyBoard 取值、默认叠层与介电常数 |
| 核对料号 | `easyboard parts C8734 C1525 …` | 每个料号一行：型号、封装、基础 / 扩展库 |
| 搜候选 | `easyboard parts --search "DC-005" "SM04B-SRSS-TB"` | 按关键字（型号、封装、类别）列候选，基础库在前，去掉社区伪编号；选定后再按编号核对 |
| 查引脚号 | `easyboard pins C8734 …` | 每个器件一行：脚号=符号引脚名 |
| 读数据手册 | `easyboard datasheet C8734 [--spec spec.json --ref U1]` | 本地解析手册引脚表（编号、名称、类型、复用功能），与符号的一致率；加 --spec / --ref 把用到的引脚名写入 pinNames；提示「没有可识别的引脚表」时人工核对 |
| 常用电路 | `easyboard circuit list`；`circuit show 名称`（说明 + 必填 / 可选参数）；`circuit add spec.json 名称 参数=值 …` | 16 个模板（电源、降压、输入防护、USB-C、RS-485、光耦输入、继电器、传感器、指示灯、按键、复位、晶振、分压等），元件值由程序算并写入规格；输出里的「待办」必须处理。`add` 前规格文件要先存在（骨架见 spec-format.md）；连到别的器件的参数写「位号.引脚」，没有 MCU 时写连接器引脚（如 `scl=J2.4`）。模板是起点：生成后可按手册和需求改（换电容值、单一电源时去掉或运算二极管），改完再 `lint` |
| 电源选型 | `easyboard circuit power vin=5 vin_min=4.4 vout=3.3 current_ma=300` | 在低压差稳压器与降压芯片中选，并给出每个候选的理由 |
| 硬件计算 | `easyboard calc list`；`calc buck vin=200 vout=100 iout=10 fsw=100k l=100u rds_hs=20m rds_ls=20m tr=25n tf=15n`；`calc derate mosfet-vds rated=650 stress=480`；`calc ecap-life …`；`calc deadtime …`；`calc i2c-pullup vdd=3.3 cb=100p mode=fast`；`calc adc-source bits=12 ts=10u cadc=5p rain=1k` | 占空比、电感纹波与有效值、损耗、效率、降额、电解寿命、死区下限、I²C 上拉范围、ADC 最大源阻抗；数值一律由程序算，不心算（见「硬件知识」） |
| 检查规格 | `easyboard lint spec.json [--parts parts.json]` | 错误必须改，建议尽量补；给 `--parts`（`easyboard parts --json C… > parts.json`）时同时核对器件降额 D01–D11：电容耐压、二极管、TVS（含钳位电压对同网络器件）、MOSFET、保险丝、稳压器输入与电流、降压电感饱和电流、电阻最坏功耗（上下拉、总线终端）；查不到应力的列为「跳过」并写明原因 |
| 仿真电源 | `easyboard sim spec.json` | 电压、稳压器余量 / 功耗、LED 电流等几行结果（`build` 也会自动跑） |
| 跑闭环 | `easyboard build spec.json --decide agent` | 每步一行，最后是十几行摘要（含 `derating` 降额核对一步，不通过只标 ⚠，不阻塞） |
| 看结果 | `easyboard summary [运行目录] [--board 名]` | 同上摘要；失败时列出关键细节 |
| 备齐评审证据 | `easyboard review --spec spec.json --read-symbols`；`easyboard review <运行目录> --spec spec.json [--release 目录] [--pins 位号 …]` | 草案检查；或读回的悬空脚、实际引脚网络、同版发版来源和原始文件路径 |
| 看板子现状 | `easyboard boards --project P`、`easyboard inspect --project P --board B` | 板子列表；走线 / 过孔 / 铺铜 / DRC |
| 删除板子 | `easyboard boards --project P --delete 板名 …` | 删除板子及只属于它的原理图与 PCB，删后回读核对；不可撤销，**先征得用户同意**（常用于清理失败重跑留下的板子） |
| 试排原理图 | `easyboard plan-pages spec.json --symbols 上次运行/steps/NN_symbol_geometry.json` | 按料号读取真实符号，一次列出所有超出 A4 的块。将接口、保护、端接或状态指示按电气用途分组后可就地再算，不写编辑器。 |
| 比较排布 | `easyboard plan spec.json --footprints <运行目录>/steps/NN_pcb_prepare.json --out plan.json`（NN 以运行目录里的文件名为准，跑过一次 `build` 才有） | 不连编辑器、几秒出结果：打印板框尺寸、排布规则通过情况、连接器板边（含自动选板边的结论）、直连条数。改规格后先用它看排布，再跑 `build` |

用同版工程读回的封装快速试放，无需为每个候选重新画原理图。运行 `easyboard plan spec.json --footprints 上次运行/steps/实际的_pcb_prepare.json --stage placement --out placement.json`，对比板框、板边、去耦与间距。位号或料号发生变化时先重新读取封装。确定候选后才进入原生写入与布线。

### 让评审结果回到下一次设计

用户授权自主完成时，保留最后一个可复现的可用版本。评审指出的每个缺陷由设计者在当前会话落实到一次真实修改，再交给评审者用原来的测试条件重测。例如单独移动一个阻容使短路转移到邻脚时，把关联器件、过孔与出线通道一起重排。明确哪条旧故障应当消失，再看修改后它是否消失、是否引入新故障。

报告里如果还有自己能执行的下一步，就继续执行。出现需要用户改变板框、接口或功能的取舍时才请用户决定。遇到真实工具阻塞时记录工程、调用、返回值和已做的恢复；电气测量需样板的项目独立列出。审核者用实际焊盘和板厂图复量原保护范围，核对用户要求的每个端口和两种插向。缩小检查范围得到的结果只适用于缩小后的范围。

供电模型中出现分摊电流时，按[电源评审](references/design-review.md)核对每个实际引脚的用途和工作状态。多口供电板按实际插线状态逐段追电。列出外部输入、连接器引脚、保险丝、防反接、端口开关和各路同时带载后的插口电压；诊断排针只量电。额定电流、共同输入压降、每路开关限流和启动分别核对。电源模型提示中间通路缺失时，用有器件参数的独立直流计算或 SPICE 复核相同工况，并保留不通过的结果。

## 流程

1. **先把愿望变成电路要实现的行为。** 保留用户原话，为每项关键功能写下「工作条件 → 必需路径 → 可观察结果」。列出供电、输入输出、关键工作状态和机械约束。
   对会改变拓扑或接口的歧义集中追问，其余按有依据的默认值推进，记下假设。
   运行目标、布线风格和信号线宽缺省时，按 CLI 的一次确认确定由用户还是 Agent 选择。
   **同一块板在同一个工程里迭代。** 开工、断线续跑或换 Agent 时先从上次运行报告找出实际工程路径和板名，写回规格的 `project.name`、`project.board`。工程已存在时，用 `easyboard boards --project 工程名` 找到工作板；即使上次构建中途失败，也先核对是否已创建。
   - 新设计且目标工程尚不存在时，用 `--target new-project` 创建一次。已有工作板的改尺寸、换料、布线、晶振实验和 DRC 重试都用 `--target modify`；需要重新排布时加 `--relayout`。用户原有板按其授权修改。
   - 需要保留已发布板另做候选，或变更铜层数时，在原工程内用 `--target new-board` 建一块工作板，记录返回的实际板名；后续尝试均在这块候选板上原位修改。工程占用时等待持有者释放。版本号、试验名和失败次数记入运行记录，不用于创建或克隆原生工程。
   - 多种布局先离线 `easyboard plan` 比较，选好再写入编辑器。交接只传工作工程、板名和运行目录；评审读取同版产物。收尾清理本次创建的临时工作目录；删除工程内失败板须经用户同意，再用 `easyboard boards --delete`。
   CLI 默认目标会随工程是否存在而变化；按上述情形显式传 `--target`，其余选择可用 `--decide agent`。默认布线 `chamfer45`、信号线 8 mil。未给 `--decide` 且缺少设置时，`build` 以退出码 6 停止并给出问句。
   运行记录默认写到当前目录的 `runs/`，需要放别处时加 `--runs 目录`。
2. **按功能块确定电路再选器件。** 先用 `circuit show` 判断模板能否覆盖工作条件、接口和动作。模板适用时用 `circuit add` 生成，并核对实际网络、处理模板列出的待办。
   自定义电路以选定料号、厂商及封装对应的手册应用图为起点。明确功能块之间的电压、信号方向和回流。
   按型号或接口查 [立创官方工程目录](references/hardware/lckfb-project-catalog.md)，核心板、USB 串口、I²C 或隔离接口可直接查 [参考电路](references/hardware/lckfb-reference-designs.md)。
   遇到多层板、BGA、DDR、MIPI、HDMI、PCIe 或射频时，读 [立创多层板案例](references/hardware/lckfb-multilayer-cases.md) 对应段落，取同类工程的连接和布局依据，以新板的器件和生产叠层定参数。
   电阻、电容、分立器件先查 `common`（已核对、基础库优先，同一阻值 0603 基础库常比 0402 多），其余给出候选料号，`parts` 核对（优先基础库，社区伪编号 C99… 不用）。
   二极管、TVS 的 1 脚不一定是阴极（SMBJ24A 与 SMBJ28A 的符号就相反），按 `common` / `pins` 给出的脚名连线。
   24 V 工业电源按 −15 % / +20 % 算上限 28.8 V（FIO-01）：`input-protect` 会选关断电压够的 TVS（24 V 时为 SMBJ33A，钳位 53.3 V），
   下游降压芯片与电容的耐压要高于钳位电压；`lint --parts` 报 D04 / D07 时按提示换 60 V 级降压芯片，不要换更低档 TVS（会在正常电压下导通）。
   24 V 数字量输入用 `opto-input`（默认 IEC 61131-2 Type 1，阻值由程序按最差条件求出）；它列出「Type 3 用电阻无解」时改用限流型输入芯片。
3. **把方案落成规格，再按独立依据反查关键网络。** 从用户要求、接口定义和具体料号数据手册推导每个功能块所需的连接。
   用 `parts`、`pins` 和 `datasheet` 核对型号、封装、脚号与复用，把连接写成 `位号.引脚号`。引脚名按手册写入 `pinNames`，可用 `datasheet … --spec --ref`。手册识别不全时查看原表和应用图，符号与手册有差异时先核对料号与封装。
   从每项功能反查 `nets` 覆盖哪些必需路径，再从 `nets` 核对每个端点的作用和连接对象。对照上电和各工作状态检查控制电平、电压与电流预算。 [从功能推导网络](references/spec-format.md#从功能推导网络)
   电源网络写 `netProps.<网>.currentMa`，按各支路最大负载相加，把设备自身消耗和承诺给外部的电流都计入（必要时写 `voltageV`）。承诺对外供电时，在该电源网络写 `externalLoadMa` 来仿真承诺负载。
   总电流用于线宽和散热核算，程序按需要决定是否铺电源铜。用 `blocks` 按功能分组，滤波电容和它的芯片同组。然后 `lint`。
   描述（`project.description`）只是说明，接口线序等事实以 `nets` 为准；lint 报 L13 时按它给出的实际脚序改描述。
   **电源从入口开始**：每路电源按「入口连接器 → 输入保护 / 输入电容 → 稳压器 → 输出电容 → 负载」组织，稳压器和它的输入、输出电容放进同一个
   block；同一路电源接了不止一个连接器（如 USB 的 5V 又从排针引出）时，写 `netProps.<网>.source` 指明入口。排布据此把稳压器转到
   输入朝入口、输出朝负载（P9），布线先布电源。
   **先定层数与回流路径**：根据布线密度和接口的参考地要求选择 `board.layers`（2、4、6、8）。四层用 L2/L3 做整板参考地，
   六层用 L2/L5、八层用 L2/L4/L5/L7 做整板参考地，电源走线或局部铺铜（不做电源平面）；层数取舍、参考面、回流、阻抗与发版核对先读 [多层板硬件资料](references/hardware/multilayer.md)，程序取值见 [多层板规则](references/layout-rules.md#多层板规格-boardlayers468)。
   层数只能在新建板子时定：已有板子改层数要 `--target new-board`。六层、八层的电源网络必须写 `currentMa`，内层承载不了的由程序限定走外层。接口有阻抗、等长或换层回流要求时，先核对板厂叠层和器件布线指南，
   把可核对的约束交给设计。Gerber 齐全和 DRC 通过只说明对应检查的结果。
   **先定结构，再排关键回路。** 从外壳和所选封装图确定插口、拨杆、指示窗、安装孔及天线净空。连接器、开关、按键和独立天线按位号识别；
   需要靠边的板载天线模块或指示灯写 `edge`。按手册布置去耦、晶振、电源和接口保护，给差分与回流留通道。用实际外形和铜层复核。 [放置顺序与复核](references/layout-rules.md#放置顺序与复核)
   **默认试排更小的板框。** 有参考尺寸时以它作起点；未给尺寸时用 `board.auto: true` 得到首版。保持功能与机械要求，再试一个有依据的更紧凑布局，比较后定版。用户要求「尽量小」时用 `board.marginMm: 1.0`。尺寸上限逐边满足；明确固定的外形和孔位按图保留，仅优化允许变化的方向。 [紧凑板框](references/layout-rules.md#紧凑板框)
   用 `edge` 指定结构要求的板边（`left` / `right` / `top` / `bottom`），用 `near` 指定主芯片去耦的目标焊盘。
   结构对位或关键回路需要精确控制时，用固定板框和 `atMm`、`rotation`，并在设计说明记录相关位号、位置和依据。改板时区分必须对准机壳的位置、需要保留相对位置的关键回路和可重新摆放的器件。已验证的局部几何可成组平移或旋转，也可自行提出其他布局，用相同负载、真实封装和最终铜线比较。
4. **预审电气，再执行并回读。** 每轮写入前先运行 `easyboard review --spec spec.json --read-symbols`，按 [独立设计评审](references/design-review.md)
   派遣电气子 Agent，根据原始要求和手册独立核对关键路径。离线时用 `--symbols` 读取同料号的已有符号记录，缺覆盖的脚号列为待核。确认缺陷先改规格。再用 `build` 生成工程。用读回的 `netlist.enet` 和关键原理图图页核对第 3 步从需求和资料推导出的连接，`verify_netlist` 的结果用于核对编辑器是否落实规格。
   修订电路后复核受影响的功能块和跨块网络。调整布局时对照修改前后的 `nets`，保持原定电气行为。
   若解决布线问题需要改变电路功能，先说明取舍并确认，再改规格。
   **实际铜线直线优先、转向用 45°。** 自动时用 `chamfer45`，间距和电气约束相同的候选中优先选转角最少的。
   布完按 [走线形状验收](references/routing-guide.md#走线形状验收) 逐层确认。遇到连续短台阶或串联直角，按网络和位置改路径，复查连通及 DRC。
   - `verify_netlist` 不一致：多半是引脚号写错。
   - `pin_names` 不一致：核对手册与料号。
   - `check_pcb` 规则不通过：P6b 列出相距不足的器件对与实际距离、P8 列出挡在电源出线走廊里的器件——去掉相关器件的 `atMm` 交给规则排布，
     或改 `edge` / `near` 提示；不要缩小间距，也不要用坐标把器件硬塞进去。P2 / P3 不通过同样改提示。
   - `pcb_prepare` 报「符号引脚号与封装焊盘号对不上」：这个料号的符号与封装没对应好，排布按引脚找不到焊盘——换同类料号（`common` / `parts --search`），
     不要改规格的引脚号去迁就。
   - `pcb_route` 报「直连线段缺失」而 DRC 为 0：程序画的某条直连被引擎改掉了，多半是排布让这条连接绕得很远。规格里若写了 `edge`，
     可比较自动选边、调整结构或原生局部修线，再按同一规则复测。
   - `floating_pins` 报 L15（必须接的引脚没写进 nets）或 lint 报 L14（器件一个引脚都没接）：规格漏了连接，不是编辑器问题。
     按描述 / 手册把连接补进 `nets`（如 Type-C 只取电：CC1、CC2 各经 5.1 kΩ 接地，A1B12 / B1A12 接 GND）。网表核对只比对规格写了的连接，
     漏写的连接还需按用户需求和手册独立复核。L16 列出的其余未接引脚逐个确认：有意不接的写进 `noConnect`，否则补连接。
   - 多层板：lint L17（多个地网络、没有名为 GND 的板级参考地）把参考地命名为 `GND`；L18（差分对用了电源或地网络）改 `differentialPairs`。
     `pcb_stackup` 报「PCB 铜层为 …，规格要求 …」：对已有板子改了层数，改用 `--target new-board`；报负片层（PLANE）：所选板子不是 EasyBoard 建的，换板子。
     `plan_routing` 报「常规引擎不能按网络限定走线层」：六层、八层板改用 `chamfer45` 或 `orthogonal`。
     `differential_check` 报错时，按实际铜线定位。线距看 `worstGapAt` 并核对成对焊盘的间隔和朝向；同层铜看 `coplanarPours` 的网络、层和坐标，按[多层板资料](references/hardware/multilayer.md)调整本地铺铜及电源路径。核对相邻参考地、换层回流和电流路径，再重跑同一工况。串阻两侧、可翻转接口的两种插向分别量。某段预布线受封装扇出限制时，可在该段显式选择 `router: "native"`，由嘉立创极速引擎按本叠层布成对铜线；观察实际产物，逐段复核。
   - `datasheet_pins` 标「需人工核对」（手册引脚表是图片等）：摘要给出了手册在本机的路径，打开找对应型号的引脚表核对，把用到的引脚名写进
     `pinNames`，汇报里写明是人工核对的。
   - `datasheet_pins` 失败（规格 `pinNames` 与手册不符）：按手册里该型号对应的那一列核对后改 `pinNames`；摘要标「已接线引脚需核对」时，
     说明手册与符号对不上（常见于一张表列了同系列多个型号），核对型号与封装后再继续，并在汇报里写明。
   - `pcb_silk` 报某些位号「放不下而隐藏」：器件太挤。用户要最小时以尺寸为准、不为位号放大板子；否则可放宽排布。不要缩小字号（字高线宽按工艺），
     汇报时告诉用户这些位号装配以坐标文件为准。
   - `pcb_route` / `pcb_stitch` 有 DRC：从坐标和网络定位冲突。按范围选择调整上游布局、约束或局部铜线，保留已验证区域。
     间距只差零点几 mil、且一方是过孔的，多半是编辑器布线引擎在连接器旁硬塞：可直接调整当前工作板。记录局部修改，重布后复核是否保留。
     按设计文档「疑难模式：连接器附近的电源入口」的顺序查：`routing_plan.json` 的 `direct.left` 里电源入口为什么留给了引擎、电源脚前方是否被别的器件挡住、`fp_slots` 步骤是否读出了槽孔；把结论报告给用户。规则见 [references/layout-rules.md](references/layout-rules.md) 的 P8 与布线第 5 条。
5. **自动发起独立评审。** 本次新画或改画的原理图、PCB 有回读结果后，按 [独立设计评审](references/design-review.md)
   调用宿主的子 Agent 工具，每轮派遣电气角色，按本次改动增派 PCB、验证角色，并在最终汇报前收取结论。各角色读取同一版产物。
   电气角色从需求推演开机、运行、故障和断电时的电流路径。PCB 角色从接口实际焊盘一路跟到芯片，跨过每颗串阻，把可翻转接口的两种插向分别核完。按本次真实数据列出仍需样机验证的性能。
   用 `easyboard review <运行目录> --spec spec.json` 定位本次版次与实际证据。接受的缺陷从电路、布局、约束或实际铜线消除根因，
   重跑后按改动范围复核。有可验证的修复继续做，报告确实缺少的证据或需要用户决定的取舍。
   EasyBoard 自身的工具缺陷写明复现方式报告给用户，不在设计运行中改工具。
   宿主缺少子 Agent 工具或派遣失败时，汇报「待独立评审」并写明原因。单独的选型、查询和环境诊断无需发起整板评审。
6. **汇报**：工程路径、板框尺寸、摘要里的结果（网表一致、直连条数、过孔、DRC、丝印隐藏的位号）、评审发现与复核结果、未接受的评审发现及理由、未解决的问题；提醒用户下单前人工复查关键网络
   （晶振、USB 差分、大电流回路，见 [references/routing-guide.md](references/routing-guide.md) 第 3.5 节）。
   能看图就看运行目录的 `pcb_routed.png` 和原理图（多页为 `schematic_png/*.png`，单页为 `schematic.png`）；不能看图读 `routing.md`、`schematic_preview.md`。

规则细节（排布、布线、铺铜、过孔）见 [references/layout-rules.md](references/layout-rules.md)，需要时再读。

## 硬件知识

选型、核算、评审或回答用户的硬件问题时，先读 [references/hardware/index.md](references/hardware/index.md)（含「易错说法速查」），再只读对应的那一份：

| 场景 | 读 |
| --- | --- |
| 拓扑选择、Buck 公式、损耗与效率、死区、栅极电阻、反激气隙 | [power-conversion.md](references/hardware/power-conversion.md) |
| MOSFET、铝电解、陶瓷电容、电感、NTC、采样方案、降额比例 | [components.md](references/hardware/components.md) |
| 功率回路、驱动回路、采样电阻布局、示波器测量 | [layout-and-measurement.md](references/hardware/layout-and-measurement.md) |
| 传导 EMI、X / Y 电容、电气间隙与爬电距离、浪涌 | [emc-safety.md](references/hardware/emc-safety.md) |
| 量产前要做哪些验证、每项怎么判 | [validation.md](references/hardware/validation.md) |
| MCU / 物联网板：去耦取值、复位与启动脚、晶振、GPIO、I²C、UART / RS-485、USB 设备、ADC、ESD、无线模块、低功耗、下载调试、首次上电 | [iot-board.md](references/hardware/iot-board.md) |
| 现场接口：防反接、保险丝、热插拔、24 V 数字量输入、光耦与隔离、继电器与晶体管输出、4–20 mA、CAN、端子与屏蔽 | [field-io.md](references/hardware/field-io.md) |
| 电机与执行器：堵转电流、H 桥、PWM、衰减、泵升、限流、步进、BLDC、电磁阀 / 风扇 / 舵机 | [motor-drive.md](references/hardware/motor-drive.md) |
| 模拟前端：运放、偏置、滤波、比较器、电流检测、NTC / RTD / 热电偶、电桥 | [analog.md](references/hardware/analog.md) |
| 电池：充电、保护板、电源路径、一次电池、超级电容、电池电压检测 | [battery.md](references/hardware/battery.md) |
| 读数据手册：绝对最大值、典型 / 保证值、热参数、引脚表与裸焊盘、勘误、分销商参数、替换料 | [datasheet-reading.md](references/hardware/datasheet-reading.md) |
| 板级热设计：结温估算、铜面积、散热过孔、外壳内温升、热测量 | [thermal.md](references/hardware/thermal.md) |
| 可制造性与下单：封装、基础库 / 扩展库、钢网、丝印、坐标、拼板、测试点、BOM | [manufacturing.md](references/hardware/manufacturing.md) |
| 连接器怎么选：电源入口、调试下载、排针排母、传感器与电池线缆、额定值与装配（每类对应已核对料号） | [connectors.md](references/hardware/connectors.md) |
| 什么时候按高速处理：临界长度、回流、阻抗、端接、差分、串扰 | [signal-integrity.md](references/hardware/signal-integrity.md) |

用法：数值用 `easyboard calc` 算；结论里写出条目编号（如 CMP-03）；标【经验】的比例要告诉用户这是经验值，公司规范不同时以规范为准；
标【未核实】的不当结论交付。涉及交流市电、隔离、千瓦级功率时，先向用户确认安规等级和认证目标，不用小板的默认做法硬套；
爬电 / 间隙等安规数值查标准表，不凭记忆写。`build` 摘要里 `derating` 报 error / warn 时，按它给出的条目编号读对应条目，换器件或改规格（比如把 TVS 换成钳位更低的型号），不要忽略；
只有一两项「跳过」的原因是缺 `netProps.currentMa` / `voltageV` 时，补上再核对。

## 规则

- 原位修改（`--target modify`）**用户原有的板子**须用户同意；本次任务第一次 `build` 新建的板子，之后重跑直接对它 `--target modify --relayout`，不必再问。不删除、不清空用户工程中的其他内容；只关闭自己打开的编辑器会话。
- **按修改范围选命令。** 只改局部铜线时，在当前工作板调整受影响的线、过孔或覆铜。`build --target modify --relayout` 清理整板走线、过孔和覆铜，包含手工铜。`reroute` 保持摆位和参考地走线及地过孔，重布其他网络。原位 `build --target modify` 的布线阶段会重建覆铜。重建前按已有运行记录列清需要继续成立的去耦、差分和回流路径。需要全板重布时，先为这些回路和邻网留出通道，优先落地关键铜，再完成其余走线。
- 换料重建、重新排布或重铺铜后，从新板回读需要保留的局部铜结构。若设计指定晶振单点回流，从每颗负载电容的地端分别追到本版 MCU 的目标 VSS，再在本版 Gerber 副本中虚切汇合点，核对各地端到主地是否断开。即使板框、网络名相同，也要重新取焊盘与过孔坐标。发现旁路就在原生 PCB 上修正，重铺、重跑 DRC、重新发版并复测。[制造图复核方法](references/routing-guide.md)
- 原位修改支持多页原理图（按规格的 layout 重新规划，器件可跨页移动）。报 `pcb_new_parts` 时原理图已完成：把列出的位号告诉用户，征得同意后加 `--relayout` 重跑（会清掉工作板原有的走线、过孔与覆铜后重排），或请用户在编辑器里摆好这些器件后再跑一次 modify。
- `build` 报运行模式不是半离线时（全离线会用过旧的离线器件库，符号和封装出错）：运行 `easyboard doctor --fix` 切到半离线后重试。
- 连不上编辑器、客户端打不开或没有窗口时：运行 `easyboard doctor --fix` 一次，再重试原命令；仍失败就把 doctor 的输出告诉用户并停止。客户端卡死需要重启时，先征得用户同意再运行 `easyboard doctor --restart`（会停止客户端）。
- 提示 PCB 未能加载时，请用户在其他窗口关闭该 PCB 标签页后重试。报 `PROJECT_BUSY`（工程正被另一个运行或来源不明的会话占用）时不要反复重试：
  先比对报告里的完整工程路径。不同工程可照常推进；同一工程由持有者保存并释放后再重试。独立宿主可能各有会话登记目录，来源不明的会话保留原状。
- 不要直接用编辑器命令行的 `session close` 关会话（包括「先 session list 再全部关掉」的清理脚本）：它不知道会话属于哪个运行，
  会把另一个正在跑的运行的会话关掉，对方中途报 `SESSION_CLOSED`。清理只用 `easyboard doctor --fix`（只关运行已结束的遗留会话）。
  同一工程同一时间只跑一个 `build` / `modify`；中途报 `SESSION_CLOSED` 时先查是否有别的程序在跑同一工程，等它结束后重跑，不要去关它的会话。
- 也不要用编辑器命令行直接 `open --path` 打开工程查看结果：它开出的无头会话没有登记，不会自动关闭，之后的运行会报 `PROJECT_BUSY`（来源不明）或「PCB 未能加载」。看 PCB 用 `easyboard inspect`（只读，用完即关），看原理图 / 布线图读运行目录里的 `schematic_png/*.png`（单页为 `schematic.png`）、`pcb_routed.png` 与 `report.md`。
- 编辑器的恢复顺序：`easyboard doctor --fix`（启动客户端、新开窗口、关闭运行已结束的遗留会话）→ 客户端在跑却没有窗口（点程序坞图标没反应）时 `easyboard window` → 仍卡死，征得用户同意后 `easyboard doctor --restart`。`PROJECT_BUSY` 里写着「另一个 EasyBoard 运行正在用」时，那是正在跑的运行（提示里有它的命令与已运行时间），等它结束，不是遗留会话。
- 报 `ENV_BLOCKED` 时先读出受限资源和本次命令的运行环境。用户已授权本机 EDA 且宿主提供权限申请时，对原命令申请本机编辑器连接与目标工程所需的目录权限，再执行同一项检查。保留预检和共享会话保护。若授权被拒、系统隐私设置仍拦截或宿主没有申请入口，记录具体错误并继续离线设计，只将依赖该权限的步骤标为阻塞。
- 不编造料号、引脚号或测试结果；拿不准的参数标为待确认。
