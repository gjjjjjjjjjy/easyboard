# 选型与功能核对

用用户给定的输入、负载和操作验证功能。额外压力测试单列。换料时复核完整型号、封装、外围配合和工作状态，特别是启动、复用与时钟。市电、隔离或千瓦级功率先确认安规与认证目标，爬电距离和电气间隙查标准表。

## 按功能块确定电路再选器件

从器件手册和应用图推导需要同时工作的资源、外围、电平和回流。可自拟方案，也可用 `easyboard circuit show` 选模板，`circuit add` 后逐项核对网络与待办。按需查[立创官方工程](hardware/lckfb-project-catalog.md)、[参考电路](hardware/lckfb-reference-designs.md)和[多层板案例](hardware/lckfb-multilayer-cases.md)，以本板料号和叠层为准。

用 `common` 或 `parts` 确认真实料号，优先基础库。用 `pins` 和 `datasheet` 核对具体封装的脚号、极性和复用，特别是二极管方向和裸露焊盘。解析不全查原表，记下页码与待核脚。

## 从功能反查网络

- 按工作状态从入口追到负载与返回端，再从每个 `nets` 端点反查用途。用 `位号.脚号` 接线，按手册写 `pinNames`，按实际连接核对接口说明。用 `blocks` 分框，滤波电容和服务的芯片同组，分页自定。
- 电源按入口、保护、转换级和各负载组织。稳压器与输入输出电容同组，多个连接器同网时用 `netProps.<网>.source` 指明入口。填 `currentMa` 和适用的 `voltageV`，计入同时工作的板载与外部负载。供电承诺写 `externalLoadMa`。[复核满载](design-review.md#三类容易出现假通过的实物检查)时查每路开关、共用压降、端口电压与启动。缺模型时保留原结论，按同工况另做电路计算或 SPICE 验证。
- 用 `easyboard calc` 复算，标明经验值与依据。用 `easyboard lint spec.json --parts parts.json` 检查选型，补齐应力参数，处理 `derating` 警告与错误。24 V 工业输入按[现场接口](hardware/field-io.md)核实输入上限、TVS 工作与钳位电压、下游耐压和光耦输入类型。D04、D07 同时复核正常供电与浪涌。
- 按密度、载流和接口要求选[叠层与参考面](hardware/multilayer.md)。自动布线支持范围见[多层板规则](layout-rules.md#多层板规格-boardlayers468)。规划供电分区、去耦、晶振、接口和回流，检查 `returnCandidates`。分地、单点地或零欧桥接按电路需要确定。

[放置](placement-flow.md)时先核外壳、孔位、接口和操作空间。用 `edge`、`near` 表达位置要求，固定板框可用 `atMm` 与 `rotation`。可变尺寸默认[试排更紧凑的方案](layout-rules.md#紧凑板框)，固定外形和机械定位按图保留。按实际资料设计禁区与护地，用[最终铜线](physical-review.md)验证。
