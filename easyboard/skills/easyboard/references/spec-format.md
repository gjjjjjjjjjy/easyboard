# 设计规格格式（spec.json）

```json
{
  "project": { "name": "demo1", "board": "stm32-ldo", "description": "一句话说明与默认假设" },
  "board": { "auto": true, "marginMm": 1.5 },
  "blocks": [ { "name": "MCU 最小系统", "refs": ["U1", "C1"] } ],
  "parts": [ { "ref": "U1", "lcsc": "C8734" }, { "ref": "C1", "lcsc": "C1525" } ],
  "pinNames": { "U1": { "24": "VDD_1", "23": "VSS_1" } },
  "nets": { "3V3": ["U1.24", "C1.1"], "GND": ["U1.23", "C1.2"] },
  "noConnect": ["U1.7"],
  "netProps": { "3V3": { "kind": "power", "currentMa": 300, "typicalMa": 60 } },
  "pcb": { "placement": { "H1": { "edge": "top" } }, "power": { "pour": "auto", "ambientC": 25 } }
}
```

| 字段 | 说明 |
| --- | --- |
| `project.name` | 工程名，仅字母、数字、中划线；也是工程目录名 |
| `project.board` | 新工程的首板由编辑器命名。原位修改填上次 `report.json` 的 `ids.boardName`，按 PCB 编号复核。已有工程新增板才指定新板名。 |
| `board.layers` | 铜层数，整数 2、4、6 或 8，省略为 2。四层的 L2/L3、六层的 L2/L5、八层的 L2/L4/L5/L7 给同一个主地网络做整板参考面。有多个地网络时，将板级参考地命名为 GND。其他层走信号和电源，用通孔换层。六层、八层内层铜薄，电流大的网络由程序限定走外层（要写 `currentMa`）。层数只能在新建板子时定，已有板子改层数要新建一块。详见 layout-rules.md「多层板」。 |
| `board.stackup` | 生产采用的板厂叠层名（`easyboard fab 4|6` 列出可选）。USB 2.0 高速差分填写四层 `JLC04161H-7628`、`JLC04161H-3313` 或六层 `JLC06161H-3313`。八层生产截面尚未收录，先与板厂确认。当前八层只填写 `board.layers`，其受控差分待支持。 |
| `pcb.routing.differentialPairs` | USB 2.0 90 Ω 外层差分对，每项填唯一 `name`、规格里的 `positive`/ `negative` 网络名，可填 `maxSkewMm`（默认 1.0）。默认每极两个主端点，两组焊盘要对向、同序。默认优先同层。需要强制换层时用 `startLayer`/`endLayer` 指明 `top` 或 `bottom`，顺序对应 `nets` 中的两个端点。 |
| `pcb.routing.differentialPairs[].terminalTap` | 单极端点有短支线时，如 D+ 上拉，用 `{"pin":"R8.1","at":"U4.6","maxMm":2}`。pin 是额外焊盘，at 是同极主端点。maxMm 按器件与项目约束给出，示例值只示格式。适用于 `planned` 两站主线上的同层贴片支路，需 CAM，可与两站 `path` 同用。每站按正、负顺序写主线焊盘，额外的 pin 只写在 terminalTap。主线独立核等长，支线另查连通、宽度、长度及参考地。 |
| `board.auto` / `marginMm` | 板框按器件占用自动确定，四周留边（默认 1.5 mm）；或给 `widthMm` / `heightMm` 固定尺寸 |
| `blocks` | 每个功能块画一个框。`name` 为框题，`refs` 为位号，`sheet` 可选，填自定页名 |
| `parts[].ref` / `lcsc` | 位号（唯一）/ 立创 C 编号（先用 `easyboard parts` 核对） |
| `pinNames` | 按手册列出当前器件的脚名，换料或删件同步更新。程序与编辑器符号逐脚核对 |
| `nets` | 网络名 → `位号.引脚号`；一个引脚只属于一个网络；未列出的引脚悬空。引脚号用 `easyboard pins` 查 |
| `noConnect` | 有意不接的引脚 `位号.引脚号`（如只取电的 USB 座的 D+ / D− / SBU、不用的 GPIO、开漏状态脚）。`floating_pins` 步骤按符号逐脚核对：两端器件的引脚、名为 GND / VSS / VCC / VDD / VBUS / VIN / CC1 / CC2 的引脚未接即停止（L15，不能写进 noConnect 了事，要补连接）；其余未接又没写进 noConnect 的列为 L16 提示。noConnect 引用了符号中不存在的脚号时报告 L19，按实际型号和封装改正。parts 里的器件一个引脚都没接时 lint 报 L14 |
| `netProps.<网>.kind` | power / ground / signal；缺省按名字判断（5V、3V3、VCC…为电源，GND、VSS…为地） |
| `netProps.<网>.currentMa` | 设计（最大）电流，决定线宽；电源网络必写 |
| `netProps.<网>.externalLoadMa` | 电源网在直流仿真工况中承担的外部负载。对外承诺 50 mA 时写 50。板载器件仍单独建模，`currentMa` 按内外总负载核算。 |
| `netProps.<网>.typicalMa` | 持续电流，用于稳压器功耗与散热判断；不写时按 `currentMa`（偏保守） |
| `netProps.<网>.voltageV` | 电压；名字里读不出时写（如 `VCC_MCU`） |
| `netProps.<网>.switchingNode` | 已有模型的升降压器 L1/L2 开关节点可写 `true`。继续设置 `kind: "power"`、载流和线宽，按实际开关回路排布。直流稳态仿真只检查 VIN、VOUT 等电源轨，开关节点波形单独核对。 |
| `netProps.<网>.source` | 这路电源的来源器件（多个连接器都接这路电源时指定，如 `J1`） |
| `netProps.<网>.pour` | true / false：强制铺 / 不铺电源铜皮；一般不写，由规则判断（散热、≥ 1 A） |
| `pcb.routing.differentialPairs[].router` | 默认 `planned`。指定 `native` 时，chamfer45 在嘉立创极速引擎实建、读回 P/N 网络组，按所选叠层的宽、距、外层和保护间距走该段。可与预布线区段混用。内联保护器件仍按 `path` 声明实际经过的焊盘。布线后用相同的实铜规则验收；原生引擎可能无法完成扇出、等长或分支。 |
| `netProps.<网>.pourAnchors` | 可选，列出同一电源网上实际需要局部电流铜皮的两个或更多焊盘，如 `["J1.1","F1.1"]`。程序按这些焊盘的位置画局部铜皮，板上远端由相应宽度的走线连接。稳压器按温升计算的散热铜皮单独保留。核对最终铜皮、载流瓶颈和满载端电压。 |
| `netProps.<网>.pourGroups` | 同一电源多支路可按本地供电回路分组，每组含至少两个真实端点。单组用 `pourAnchors`。见[分区示例](placement-flow.md) |
| `pcb.routing.reviewWindows` | 逐层量测敏感区。按物理层号从顶到底填写。`quiet` 核对穿越线和过孔外缘，`noPour` 核对实际禁铺及铜面。默认只测，外层 `noPour` 加 `"write":true` 在布线阶段按锚点焊盘外边界加 `marginMm` 实画。仅替换本板工具登记的区域 |
| `pcb.routing.groundInputStraps` | 仅用于原厂明确要求接地的静态配置输入。例：`{"U1.19":5}` 表示该焊盘到地过孔的短线宽 5 mil。先核对订货号、手册脚名、输入用途和已指定叠层的外层铜厚。原有地网、地孔、间距和其他电源回流保持原尺寸。在最终 PCB 和制造图量本脚引线和孔，再查它接入主地。 |
| `netProps.<网>.topOnly` | 独立的顶层敏感信号写 true。优先在器件面预布，极速引擎将余线限在顶层。发版从实际 PCB 核对走线、弧线和过孔。 |
| `netProps.<网>.widthMil` | 强制线宽（一般不写，按电流计算） |
| `pcb.placement.<位号>` | `edge` 为任意器件指定板边（`left` / `right` / `top` / `bottom`）。`near` 为主芯片去耦电容指定目标引脚，如 `U1.24`。精确机械位置用 `atMm` 和 `rotation`。坐标以固定板框左下角为原点，单位 mm，旋转角度单位为度。 [放置顺序与复核](layout-rules.md#放置顺序与复核) |
| `pcb.routing` | `style`、`signalWidthMil`（命令行参数优先） |
| `pcb.power` | `pour`：auto（默认）/ off；`ambientC`（默认 25，装外壳可写 40）；`tjLimitC`（默认 100） |
| `schematic.layout` | `zones` 默认按块顺序排版。`pages` 可用 `blocks[].sheet` 自由分页，同名合页，空间不足续页。旧规格只写 `pages` 时按顺序合页 |

引脚号写封装引脚号（如 LQFP48 的 1–48，Type-C 的 A4B9）；两脚器件写 `1`、`2`，LED 以 `easyboard pins` 为准
（KT-0603R：1 = 阳极，2 = 阴极）。完整示例见 `examples/*/spec.json`。

## 从功能推导网络

先沿用户要求的工作状态想一遍电路。对每个功能块，从供电入口或信号来源走到负载或输出，带上使能、默认状态和回流。
把手册中对应型号与封装的引脚表、应用图和接口定义转换为简短的预期连接描述，然后按实际符号脚号写入 `nets`。画图前用 `easyboard review --spec spec.json --read-symbols` 检查 `nets` 和 `noConnect` 中的脚号，修正报告的 L19、L20。
复核时以原始依据为起点，逐项在 `nets` 内找到完整电气路径。这样可以查到整条网络漏写的情况。

例如「读一个外接 I²C 传感器」需要对照器件与接口资料，确认主控与连接器各自的 SCL、SDA 脚号、
双方的供电与共地、上拉所连接的电压和地址配置。复核时从这些要求逐项追到 `nets`，再将关键连接与编辑器实际导出的网表对照。

`pcb.routing.engineTimeoutSeconds` 可显式指定本工程每个原生布线作业的时间预算，单位为正整数秒。未填写时多层板 900 秒、双层板 300 秒。先看本作业的日志、迭代轮次、剩余网络和改善趋势。引擎持续取得进展时可选更长预算；相同网络多轮无解时优先修改出脚、走廊和拓扑。超时保留现有已保存工程，当前未完成的路由结果不会算作验收通过。


引脚名按确切料号、封装与脚号填写。例如同一脚号的表格列出 `PD0` 和 `OSC_IN`，符号标为 `PD0-OSC_IN` 时可以注明所用功能。低有效标记须有手册名称、功能栏或原图依据。仅用数字命名的保护器件符号按封装脚位图验证并记录通道；同为 I/O 的两组也可能互不相通。

高速对在同一网络上顺次穿过 ESD 等中间焊盘时，可在对应的 `differentialPairs[]` 项加 `"path": [["J2.3","J2.2"],["D1.1","D1.3"],["R1.1","R2.1"]]`。每行依次是该站的正、负焊盘，每一极必须完整覆盖该网上的焊盘。规划逐段经过这些焊盘，回读按整条网络量等长、宽距、参考地和换层。同网 USB-C 镜像起点用前两行分别列出 A6/A7 与 B6/B7，按两种插向分别测量到芯片的整链。

使用带四个 USB 2.0 数据触点的 USB-C 母座时，先查原厂端子图。四个触点在同一外层、同一直线时，可让 `path` 的前两站依次为 `["J1.A6","J1.A7"]` 和 `["J1.B6","J1.B7"]`，或按实际出线侧交换两站，然后接保护器的信号焊盘、串阻等。规划器在引脚端头外为同极触点找两条短接线，再从第二组触点出线。离线比较用对应料号的原生 `pcb_prepare`，保留层号和焊盘形状。若报串阻自己的另一焊盘挡路，检查信号应从哪端进入、从哪端离开，再调整串阻方向和前后两级的位置。程序在现有差分验收中另外测两个插向到终点的实际路径。有效线距、参考地、地孔与两面偏斜仍分别核对。其他触点编号、非同排封装及内部短接型号按各自器件图处理。
