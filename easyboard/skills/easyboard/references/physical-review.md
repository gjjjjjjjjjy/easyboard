# 关键回路与装配复核

按本板需求、实际料号、叠层与工艺定限值。局部修改只查受影响的回路和邻网，整板交付逐口、逐时钟、逐电源支路核对。自动、混合和自主方案用同一口径。记录工况、端点、最差位置与量值，区分确认缺陷、待核和建议。

## 自动量测与自主设计

- **运行目录**　`easyboard review "$run" --brief --recheck-copper` 复量实铜。按 `critical.json` 查 `critical-copper.json` 的 `nativeNetworks`、焊盘、层、线、孔和规则。
- **原生文件**　`easyboard review 板.epro2 --recheck-copper` 仅筛直段并按需估算局部串扰（也支持 `.epcb2`）。同一 PCB UUID 可加 `--compare-routing 旧版.epro2`。另查[配对执行](native-routing.md#核对结果)、[总线配长](#总线配长)、实际间距和沿线参考铜。
- 改线后重铺、回读，独立查[转角与短台阶](routing-guide.md#走线形状验收)、飞线和 DRC。手工调整保留来源与复现方法。
- **分区**　原生工程可用 `python3 scripts/native_pours.py 原版.epro2 改版.epro2` 比较正片区与负片填充。按源、负载、散热和回流查实铜。核对 `plannedPours`、最终优先级、`zones.observedPower` 和 `zones.power`。`sharedLayers` 表示同片接入，另量热焊盘辐条、窄颈与跨层连接。外层铺地或留空看参考面和回路。用户指定的分区保留原要求。
- **禁区**　`reviewWindows` 默认只量测。`quiet` 查外来线和孔，外层 `noPour` 加 `write:true` 才实画禁铺。用 `zones.windows` 核对窗口、层、覆盖、实铺与相邻参考面。去孤岛区另计。移动器件时同步检查设计禁区。缺层、面积或轮廓时用制造图复核。
- **坐标**　焊盘、线、过孔用绝对 mil，`fills[].polygon` 和 `lineWidth` 用 10 mil，`physical_zones.pour_paths` 处理弧，禁区路径用 `scale=1`。按 `fill` 区分实铺和辐条。`physicalLayer` 从顶面计，`layer` 与 `byLayer` 为编辑器 ID。

## 从原件定位

源文件按[本版证据](design-review.md#交给评审的证据)选取。原生工程先确认 `easyboard boards --project 工程名` 与 `easyboard inspect` 返回的板名、PCB ID 和就绪状态。自写查询时在同一会话用 `open_board_pcb` 打开指定板。

- 运行产物可用 `python3 scripts/review_paths.py "$run" "$step" --gerber "$zip"`，`$step` 指本版含 `output.routed` 的步骤。未出包先省略 `--gerber`。按真实用途补查网名匹配遗漏的回路。
- 盘边间量长用 `easyboard trace-span "$run" 网名 起点位号.脚号 终点位号.脚号`。`padBranchMm` 是到指定路径的额外长度，公共段只计一次。层间同坐标需实孔连接。需 Shapely，可装 `.[cam]`。弧线、覆铜分流或多解路径按同版 Gerber、孔和网表复量，未量出项标待核。

## 规则依据与换料

换料按完整型号与封装核对方向、符号脚号、焊盘、热焊盘、极性、引脚功能及原有连线。原理图逐页查 `schematic_check.componentChecks` 的相交项和 `uncheckedComponents`。装配另看实物外形。

## 总线配长

按器件时序和端点确定分组及容差。分别核对 P/N 与各通道相对时钟的偏差。达到要求即可。先缩短绕路，确需补长时在同层改线形，避免为凑长度打孔。扇出、避障或回流需要时可重选通道和换层点，再按本版实铜复测。

- `python3 scripts/native_bus.py 原版.epro2 改版.epro2 --group '时钟网名' '数据前缀*'` 按直线和圆弧量分层长度及孔位变化。单版可省略第二个文件，多组重复 `--group`。新增或移孔按用途检查，平面长度含分支，端点路径单独量。传播时延另计孔深、层别和封装。
- 差分优先同层、成对换层。特殊端点两支扇出不同，按真实进出层、孔和支节逐极复核耦合、偏差与返回路径。规格内 USB 2.0 外层检查器按成对换层验收。圆弧或非对称路径超出其量测范围时保留原检查结果，附同版专项量测，区分工具限制和已证实的超限。缺证据的项继续待核。

## 去耦与地回流

- 按全线宽投影到实际参考面，分清本线孔避空、邻孔避空和地缝。区分中心线跨越和线边侵入。相邻信号层按介质厚度和实际线宽检查微斜段、弧线及直线的长距离重合。
- 按线与孔环接触确定进出层。换参考面时核实地孔连通两面，分别量到两支的距离和避空绕行。调整后重测邻网。分地、零欧和单点连接按原理图与 `nets.*.returnSpans` 验证。
- 高频去耦追电源脚、电容两端、参考面及对应 VSS/VSSA。可用 `pcb.placement.C6.near` 指定实际脚号。查 `decoupling`、`unassigned`、`branches` 和 `groundExits`，区分储能和滤波。核查串接电容焊盘、共享细引线和共用地孔。`trackOnly` 只量显式线，`groundExits` 只认单段直连通孔，另查实铺和接地。
- 密脚反复失败时对照 `groundVias`、`routing_plan.json` 里的 `direct.tracks` 和 `direct.left`，按真实焊盘间隙查出口和同封装障碍。已直连仍报错时追到源头。

## USB 差分对

- 按功能和速率识别端口。纯供电查协商与供电回路。数据口按脚号和真实叠层选参考面、线宽、间距和阻抗。可表达的区段逐段声明 `pcb.routing.differentialPairs`，核对 `usbAssignments`、`usbSpans[].assignments` 与 `differential_check` 的覆盖。原生模式读回编辑器差分组。保留原组，仅释放本次临时组。
- 每个 Type-C 数据口的两个插向分别从插座追至芯片。按实际焊盘核对极性、ESD 通道、共模器件和串阻。同网支节分开量，跨器件两侧分段累加。`usbSpans` 仅覆盖识别出的盘边路径，确认终点、最坏偏差、支节与过孔，补查未识别部分。
- `easyboard trace-usb-c "$run" J1 正端焊盘 负端焊盘` 用于标准触点。量并联保护支节时取保护器之后的同网端点。复核扇出、保护器供电、地孔、耦合、缩颈和换层。参考地问题看 `referenceVoids` 的避空、坐标和采样。换通道先核对厂家脚图。支线按原预算验收，阻抗估算和实测分列。

## 晶振与时钟

逐芯片查时钟源。无源晶体反馈优先短直、低寄生，量两支和负载电容支路。差分时钟按指定电气标准处理。查负载、杂散和起振裕量。

用 `clockWindows` 初筛，按真实外形和厂家指南复核晶体、电容、邻层信号、开关节点和参考地。按需实画禁布、禁铺、护地或局部地，逐层确认接回位置与其他信号的连续参考面。

采用单点地时，从各电容地端追到目标 VSS，在[制造铜副本](routing-guide.md#晶振局部地的制造图复核)虚切汇合处。验证切前连通、切后局部仍互连且与主地断开。用 `return_path.py --spacing-window GTL xmin ymin xmax ymax` 复量其他位置的间隔，按实际层和工艺选窗并核对两侧铜面。仍连通时用 `--explain-bypass` 查旁路。起振及抗扰另验。

## 大电流与开关回路

- 从最低输入和最大同时负载分清主干、支流、持续、峰值、浪涌和故障。查 `trackWidths.below`，1 A 起列出低于目标主干宽度的线段坐标。按实铜厚、宽度、长度、辐条、孔铜和分流核算损耗、最远端压降与温升。`python3 scripts/trace_span.py PCB回读.json 网名 起点 终点 --pad-exits` 可查盘边出口，出口数只反映几何。
- 开关变换器分别追导通与关断回路，查 VIN、VOUT、SW、反馈、使能、输入旁路、去耦地和电感。核对实装分压、功率、效率假设、保护额定、稳压器热裕量与瞬态。低平均电流的快速开关和脉冲支路也按实际工况核查。

## 接插件装配

用 `assembly` 的 `overlaps`、`missing` 和第 48 层外形，结合机械图、实际安装面、方向、原点及公差检查所有相邻组合和投影包含。另核配接件、线束弯折、手指、跳帽、工具与操作行程。`edgeGaps` 和 P6b 只筛焊盘距离。复核安装孔、天线净空与分板受力。记录最紧位号对、最小净距及插拔方向。

用同版 CPL 校核实物。`review_paths.py` 查横竖丝印中心线交点，背面可用 `--silk GBO`。只关联有唯一原点和候选框的器件。另查线宽、斜线、弧、文字、近邻与嵌套。实体干涉要调整位置或朝向，丝印冲突另改标注，修改后复测邻件。
