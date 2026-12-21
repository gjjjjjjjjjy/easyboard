# 命令速查

CLI 未给运行目标、风格或线宽时按一次确认决定由用户还是 Agent 选择。默认 `chamfer45`、信号线 8 mil，缺参数退出码 6。`--runs` 指定运行记录目录，默认 `runs/`。

| 目的 | 命令 | 输出 |
| --- | --- | --- |
| 环境 / 打不开 | `easyboard doctor`，有 ✗ 时 `easyboard doctor --fix` | 逐项检查客户端、环境、连接、窗口；`--fix` 自动启动客户端、新开窗口 |
| 常用器件 | `easyboard common`；`common R 4.7k`、`common C 10u --min-v 16`、`common TVS --min-v 24`、`common --text SS34` | 已核对的通用器件表（包括 E24 电阻、电容、二极管、TVS / ESD、MOS、三极管、晶振、磁珠、保险丝、连接器、运放、接口芯片等），基础库在前，8 脚以内显示符号脚序；被动器件先查这里，表里没有再用 `parts` 核对 |
| 工艺取值 | `easyboard fab [2|4|6|8]` | 嘉立创两层 / 四层 / 六层 / 八层：编辑器 DRC 规则（设计以它为准）、官网加工能力、EasyBoard 取值、默认叠层与介电常数 |
| 核对料号 | `easyboard parts C8734 C1525 …` | 每个料号一行：型号、封装、基础 / 扩展库 |
| 搜候选 | `easyboard parts --search "DC-005" "SM04B-SRSS-TB" --limit 5` | 多个关键词一次提交，跨词合并料号取详情。选定后按 C 编号核对。接口异常与零命中分开报告 |
| 查引脚号 | `easyboard pins C8734 …` | 每个器件一行：脚号=符号引脚名 |
| 读数据手册 | `easyboard datasheet C8734 [--spec spec.json --ref U1]` | 本地解析手册引脚表（编号、名称、类型、复用功能），与符号的一致率；加 --spec / --ref 把用到的引脚名写入 pinNames；提示「没有可识别的引脚表」时人工核对 |
| 常用电路 | `easyboard circuit list`；`circuit show 名称`（说明 + 必填 / 可选参数）；`circuit add spec.json 名称 参数=值 …` | 16 个模板（电源、降压、输入防护、USB-C、RS-485、光耦输入、继电器、传感器、指示灯、按键、复位、晶振、分压等），元件值由程序算并写入规格；输出里的「待办」必须处理。`add` 前规格文件要先存在（骨架见 spec-format.md）；连到别的器件的参数写「位号.引脚」，没有 MCU 时写连接器引脚（如 `scl=J2.4`）。模板是起点：生成后可按手册和需求改（换电容值、单一电源时去掉或运算二极管），改完再 `lint` |
| 电源选型 | `easyboard circuit power vin=5 vin_min=4.4 vout=3.3 current_ma=300` | 在低压差稳压器与降压芯片中选，并给出每个候选的理由 |
| 硬件计算 | `easyboard calc list`；`calc buck vin=200 vout=100 iout=10 fsw=100k l=100u rds_hs=20m rds_ls=20m tr=25n tf=15n`；`calc derate mosfet-vds rated=650 stress=480`；`calc ecap-life …`；`calc deadtime …`；`calc i2c-pullup vdd=3.3 cb=100p mode=fast`；`calc adc-source bits=12 ts=10u cadc=5p rain=1k` | 占空比、电感纹波与有效值、损耗、效率、降额、电解寿命、死区下限、I²C 上拉范围、ADC 最大源阻抗；数值一律由程序算，不心算（见「硬件知识」） |
| 检查规格 | `easyboard lint spec.json [--parts parts.json]` | 错误必须改，建议尽量补；给 `--parts`（`easyboard parts --json C… > parts.json`）时同时核对器件降额 D01–D11：电容耐压、二极管、TVS（含钳位电压对同网络器件）、MOSFET、保险丝、稳压器输入与电流、降压电感饱和电流、电阻最坏功耗（上下拉、总线终端）；查不到应力的列为「跳过」并写明原因 |
| [电源仿真](#电源仿真) | `easyboard sim spec.json` | 电压、稳压器余量与功耗、LED 电流，支持独立 ngspice 和嘉立创扩展 |
| 整板构建 | `easyboard build spec.json --target modify --decide agent` | 已有板指定 `project.board`。首建工程改用 `--target new-project`，省略目标时已有工程可能新增板。另核 `derating`。 |
| 看结果 | `easyboard summary [运行目录] [--board 名]` | 同上摘要；失败时列出关键细节 |
| 跨轮接手 | `easyboard review "$run" --brief` | 首页给出覆盖和首批待办。`--page N` 续读，`--all-pages` 一次取全。已读本轮交接时只查缺项 |
| 复查历史铜线 | `easyboard review "$run" --recheck-copper` | 从原始读回重算，`--brief` 定位参考地缺口，`--json` 的 `differentialRecheck.referenceSites` 对照同轮预布孔、布线后孔位和孔心同网线端所在层。保留旧线时另查原有过孔 |
| 逐端追线 | `easyboard review "$run" --trace J1 U1.2 U1.3 [--spec spec.json --release "$release"]` | 实际脚名、同网端点、该版实铜和 IPC。`--json` 展开大网。需要全部原件时用下一行。 |
| 备齐评审证据 | `easyboard review --spec spec.json --read-symbols`；`easyboard review <运行目录> --spec spec.json [--release 目录] [--pins 位号 …]` | 草案检查；或读回的悬空脚、实际引脚网络、同版发版来源和原始文件路径 |
| 看板子现状 | `easyboard boards --project P`、`easyboard inspect --project P --board B --net D+ D- --json` | `--net` 按 PCB 实际网名选读。查看飞线、正片覆铜顺序、内电层、线宽、网络类和等长组。`traceReview` 列全板串联直角、同层线宽变化、收窄位置及逐网过孔数。网总长含支线 |
| 原生 3D | `easyboard preview3d --project P --board B --view iso --out pcb_3d.png` | 用户需要预览或展示时再开。视角可用 iso、top、bottom。省略 --out 保留窗口。核实连接器等模型已加载 |
| 删除板子 | `easyboard boards --project P --delete 板名 …` | 删除板子及只属于它的原理图与 PCB，删后回读核对；不可撤销，**先征得用户同意**（常用于清理失败重跑留下的板子） |
| 试排原理图 | `easyboard plan-pages spec.json --symbols 上次运行/steps/NN_symbol_geometry.json` | 按料号读取真实符号，一次列出所有超出 A4 的块。将接口、保护、端接或状态指示按电气用途分组后可就地再算，不写编辑器。 |
| 比较排布 | `easyboard plan spec.json --footprints <运行目录>/steps/NN_pcb_prepare.json --out plan.json`（NN 以运行目录里的文件名为准，跑过一次 `build` 才有） | 不连编辑器、几秒出结果：打印板框尺寸、排布规则通过情况、连接器板边（含自动选板边的结论）、直连条数。改规格后先用它看排布，再跑 `build` |

候选比较沿用 `plan` 的封装来源。加 `--compare 方案甲.json 方案乙.json` 看实际位置、出线障碍和变化的条件。加 `--explore U3` 仅对指定可动位号试转。固定板框下，若中间器件两侧差分通道都受阻，还会按两侧实盘位置试对齐。保留原规格和工程。输出记录其他被自动排布带动的器件。按实物复核接口方向、装配空间和受影响回路。

可选局部 RSI。举例 `easyboard plan spec.json --footprints "$run"/steps/*_pcb_prepare.json --explore U3 U5 --rsi 6 --out trials.json`。仅指定可动位号，保留机械定位。默认单轮各自从原规格开始，加 `--rsi N` 后把有进展的摆位带入下一轮，合计最多 N 个自动候选。相同实排与去耦安排复用布线结果。端点短支线可指定支线器件，在固定板框内按已声明长度试摆，保留主线端点。另给的 `--compare` 草案独立评估。查看 `rsi.change` 累计参数、`rsi.steps` 指向的 `attempts` 数组下标和 `rsi.stop` 停止原因。封装来自同规格的失败运行时，`rsi.prior` 保留失败原因，差分检查失败且留有原始铜线时自动复量。未分配的 USB 段由模型按端点确认。退出码 0 表示比较已执行。检查余下障碍、孔位和实铜后再判定结果。

用同版工程读回的封装快速试放，无需为每个候选重新画原理图。运行 `easyboard plan spec.json --footprints 上次运行/steps/实际的_pcb_prepare.json --stage placement --out placement.json`，对比板框、板边、去耦与间距。位号或料号发生变化时先重新读取封装。确定候选后才进入原生写入与布线。

## 电源仿真

`easyboard sim spec.json` 和 `build` 默认用独立 ngspice。只复核电源时可给 `sim` 加 `--parts parts.json --symbols NN_symbol_geometry.json` 复用同版记录。按需选择一个入口。

- **自动核对**　指定 `--lceda-extension DIR`，Node.js 本地运行用户信任的嘉立创官方 NGspice 扩展（目录含 `extension.json` 和 `iframe/wasm/`）。按 `sim.json` 报告计算工作点、负载覆盖与假设。启动浪涌、时序和高速信号另核。
- **面板查看**　用户要求在嘉立创中查看时，先在原工程打开官方扩展面板并保存面板内容。`--lceda-panel` 将额定输入的单点 DC 网表发到编辑器公共主题，订阅者可见，会替换面板网表。仅发布时记待核，可手动导入 `sim-panel.cir`。
