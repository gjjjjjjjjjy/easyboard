# 信号完整性：什么时候按高速处理，要做什么

标注含义见 [index.md](index.md)。本文写判断标准和原理；两层板的回流与跨地缝、晶振、USB 差分走线的具体做法与 3W 的出处见
[../routing-guide.md](../routing-guide.md) 第 2 节与 3.4，不在此重复。EasyBoard 当前面向以 MCU 为核心的两层 / 四层板，多数网络可以当集总电路处理；
本文用来判断**哪几根线不能**，以及以后扩展到高速接口时要先补哪些资料（SIG-07）。

## SIG-01 判断标准：看边沿，不看时钟频率

- 要不要按传输线处理，取决于信号**上升时间 tr** 与走线**延迟 TD** 之比，而不是时钟频率：1 MHz 的时钟如果由 1 ns 边沿的驱动器输出，
  反射和振铃问题与 100 MHz 时钟一样。信号所含的最高频率约为 `BW ≈ 0.35 / tr`（tr 按 10–90 %）。【公式】
- 延迟 `TD = L·√εeff / c`。FR-4（Dk ≈ 4）里信号约 15 cm/ns（6 in/ns，约 165 ps/in）；外层微带的 εeff 介于空气与板材之间（约 3.3），稍快，按 15 cm/ns 估算偏保守。【公式】
- **临界长度** `Lcrit = v·tr / k`：TD < tr / k 时走线可以当成一个集总电容，不必控阻抗、不必端接。Bogatin 取 k = 3，即 `L[in] < 2·tr[ns]`；
  更保守的取法是 k = 6（Johnson & Graham 书中写 1/6、至多 1/3，部分 EDA 厂商博客也建议 1/6）。【公式，k 的取值为经验】
- 算例（v = 15 cm/ns）：tr = 1 ns 时 Lcrit 为 5 cm（k = 3）或 2.5 cm（k = 6）；tr = 500 ps（USB 高速）时只有 1.25–2.5 cm；tr = 4 ns（USB 全速下限）时 10–20 cm。【公式】
- tr 读芯片手册的 I/O 交流特性（输出上升 / 下降时间，随负载电容、电源电压、驱动档位变化），按最快的情况算；USB 全速上升时间 4–20 ns，高速 500 ps。【手册】
- MCU 的 GPIO 输出速度（驱动档位）直接决定边沿：档位越高，EMI 与同时开关噪声越大（ST AN4899）。用满足时序的最低档，并按手册的最坏值核对时序。【手册】
- 超过临界长度的线要做两件事：受控阻抗（SIG-03）和端接（SIG-04）。小板上常需要算一下的是 SPI / QSPI / SDIO 的高速档、外部时钟输出、高速 USB、
  以太网 RMII 一类接口；低速 GPIO、I²C、UART 在几厘米的板上通常是集总的。【经验】

## SIG-02 回流路径与参考平面

- 高频回流走阻抗最低的路径，也就是信号线正下方的相邻参考平面；信号要有连续的参考平面，信号与回流围成的环路才小。【手册】
- 跨越平面分割或空洞时回流被迫绕行：辐射增大、延迟变长、干扰相邻信号、抖动增大与幅度下降。实在避不开时在跨越处放 ≤ 1 µF 的缝合电容。
  两层板上**底层走线切出的地缝就是分割**，做法见 routing-guide 第 0 节第 2 条与 3.4。【手册】
- 四层板换层：信号换层，参考平面也跟着换。两个参考面都是地时，在换层过孔旁 200 mil（约 5 mm）内对称打地过孔；参考面从地换成电源时，
  回流要经电容过渡，TI 不建议高速信号以电源平面为参考。【手册】
- 多电源域分割的电源平面上方不走高速线；高速差分线距参考平面边缘 ≥ 90 mil、距平面空洞 ≥ 1.5 倍线宽（TI）。【手册】
- 1.6 mm 两层板的参考平面在约 1.5 mm 之下，四层板外层到第 2 层约 0.2 mm：同样的走线，两层板的回流分布更宽、环路更大，串扰与辐射都更大。
  关键信号多或需要受控阻抗时，上四层是最直接的改进。【经验】

## SIG-03 受控阻抗：叠层决定线宽

- 微带线阻抗主要由线宽 w 与到参考平面距离 h 之比、以及介电常数决定，阻抗一定时线宽大致与 h 成正比。按 Hammerstad–Jensen 微带公式估算（εr 4.4–4.5，不含阻焊）：
  50 Ω 线宽在 h ≈ 1.5 mm（1.6 mm 两层板）时约 2.8 mm，h ≈ 0.7 mm（0.8 mm 两层板）时约 1.3 mm，h ≈ 0.22 mm（四层板外层）时约 0.4 mm。
  第一个值与 routing-guide 1.2 节引用的约 110 mil 一致。【公式】
- 所以**两层板很难做 50 Ω 细线**：1.6 mm 两层板的 50 Ω 线约 2.8 mm 宽，接不进细间距引脚，普通 0.25 mm 信号线的阻抗远高于 50 Ω；
  而且嘉立创**双面板不管控阻抗**，只管线宽线距 ±20 %。两层板上要接近目标阻抗，只能用共面结构（同层两侧铺地、间隙小，由侧面地决定阻抗）或减薄板厚。【公式，手册】
- 嘉立创四层及以上可选阻抗管控：公差选 ±10 % 才按阻抗管控，选「无要求」或 ±20 % 只管线宽线距；多层板阻抗测试在 1 GHz 以内，更高频率要用高频板材。【手册】
- 线宽从嘉立创阻抗计算工具取，**不沿用别的叠层的线宽**：工具按层数、板厚、铜厚、目标阻抗给出线宽和叠层，单端 20–90 Ω、差分 50–150 Ω；
  4–8 层默认南亚 NP-155F，DK 是工厂按实测反推的；外层只支持 1 oz。推荐选「方案一」（成本最低、交期最快），下单时选同一叠层。【手册】
- 计算器给的是标称值，线宽、介质厚度和 DK 的偏差都会让实际阻抗偏移；阻抗目标看公差带（如 USB 的 ±15 %），不追求小数点。【经验】

## SIG-04 端接：点对点线用源端串联电阻

- 源端串联端接：在驱动器引脚旁串一个电阻，使 `Rout + Rs = Z0`，即 `Rs = Z0 − Rout`（Rout 为驱动器输出阻抗）。电阻要紧靠驱动端，否则两者之间那段线自己会反射。【公式】
- 原理：串联后线上先传出半幅的台阶，到开路的接收端反射叠加成全幅，反射回到源端被电阻吸收。所以**接收端要在线的末端**；挂在线中途的负载要等反射波经过
  才看到全幅，在半幅台阶附近可能误判——串联端接最适合点对点，多负载要核算时序或改拓扑。【公式】
- 不端接时源端反射系数 `Γs = (Rout − Z0)/(Rout + Z0)`：25 Ω 驱动器接 50 Ω 线、末端开路，第一个台阶为 `V·Z0/(Z0 + Rout)` = 2/3 V，末端叠成 4/3 V（过冲 33 %），之后按 Γs = −1/3 来回振铃。【公式】
- Rout 从 IBIS 模型或手册的输出特性推算，不知道时仿真扫描几组阻值；MCU 时钟、SPI 一类线常用 22–33 Ω（IOT-06）。只在确认需要时加，
  布局时可预留 0 Ω 焊盘，调试时再换值。【经验】
- 末端并联端接（到地、戴维宁、RC）有静态功耗或改变电平，MCU 小板少用；差分总线按其规范在两端放终端（RS-485 见 IOT-06）。【经验】

## SIG-05 差分对：阻抗与长度匹配

- 规范值：USB 2.0 差分 90 Ω ±15 %、单端 45 Ω ±15 %；有的厂家指南收紧到 ±10 %（routing-guide 3.4 中 TI 的 81–99 Ω、乐鑫）。
  以太网 10/100 的 MDI 差分 100 Ω ±10 %，MII 单端 50 Ω ±10 %。【手册】
- 长度匹配按时间差换算：`ΔL = Δt·v`，按 15 cm/ns，10 ps 约 1.5 mm。【公式】
- 量级：USB 高速对内长度差 TI 要求 ≤ 50 mil（1.27 mm），整条链路（含线缆与对端板）的偏斜预算是 100 ps，约 0.6 in；USB 全速偏斜 1–5 ns 级，几乎不用刻意等长；
  以太网 MDI 每根 < 2 in，10/100M 对内 ≤ 50 mil、千兆 ≤ 20 mil；MII 每根 < 6 in。【手册】
- 等长绕线放在长度不一致的那一端附近；差分对之间间距 ≥ 5 倍线宽，与其它信号至少 30 mil，与时钟或周期信号至少 50 mil。【手册】
- 差分对同样要连续的参考平面（SIG-02），走在紧邻地层的外层、少换层、不放测试点（DFM-07）。两层板上 USB 高速的 90 Ω 只能靠共面结构接近（SIG-03），
  对阻抗有硬要求时上四层。【手册，经验】

## SIG-06 串扰与 3W 一类经验规则

- 串扰只在边沿变化时发生，平行走线时最大；它取决于线间距与到参考平面距离之比和平行长度，而不只是间距。缩短平行段、拉开间距、减小到参考平面的距离都能降低串扰。【经验】
- **3W**（线间距 ≥ 3 倍线宽）是保守的经验值，针对介质较厚、走线在地平面之上的情形；介质很薄时可以小于 3W。差分对之间 TI 用 5W（SIG-05）。【经验】
- 1.6 mm 两层板 h 约 1.5 mm，0.25 mm 线的 3W 只有 0.75 mm，远小于 h，耦合仍然可观：时钟等敏感线要缩短平行段、中间加地线并打孔，或换层正交（routing-guide 第 2 节第 9 条）。【经验】
- 常见近似「串扰 ∝ 1 / (1 + (s/h)²)」（s 为间距，h 为到参考平面高度，只对微带较准）只看到二手转述，作趋势参考。【未核实】

## SIG-07 扩展到高速接口时要准备的资料

EasyBoard 以后支持更高速的接口时，下面的资料要先拿到，再定叠层和布线；没有这些不要凭经验值布线。

| 接口 | 先拿到的资料 | 要从资料里取的数 |
| --- | --- | --- |
| 通用 | 板厂叠层与阻抗计算结果；芯片的硬件设计 / layout 指南与参考设计 PCB；IBIS 模型；接口规范的电气与时序要求；SI 仿真工具 | 各网络线宽 / 间距、长度与偏斜上限、端接方式与阻值 |
| 以太网 10/100 | PHY 手册的 layout 章节、TI SNLA387 一类 PHY layout 清单、网络变压器与 RJ45 手册、EMC 方案（屏蔽壳与中心抽头的处理） | MDI 阻抗与长度（SIG-05）、变压器下方的挖空方式、ESD 器件位置 |
| DDR | JEDEC 对应代的 DDR 标准、处理器厂的 DDR layout 指南、存储器厂的点对点设计说明（如 Micron TN-41-13、TN-40-40）、双方的 IBIS 模型 | 拓扑（点对点 / fly-by）、字节组与地址命令组的长度匹配、VREF / VTT、所需层数 |
| 高速 ADC | ADC 手册与评估板 PCB、ADI MT-031（接地）、时钟源的相位噪声 / 抖动指标、数字接口（LVDS、JESD204B 一类）规范 | 时钟抖动允许值、模拟前端与数字部分的分区、参考与去耦 |

- 时钟抖动限制的 SNR：`SNR = 20·log10(1 / (2π·fin·tj))`（假设 ADC 分辨率无限、只有抖动）；fin = 10 MHz、tj = 10 ps 时约 64 dB，tj 是 ADC 孔径抖动与外部时钟抖动的方和根。【公式】
- 共同点：受控阻抗基本要四层以上；先定叠层再算线宽；做完用 TDR 或示波器（带宽留足、接地见 LAY-04）实测关键网络。射频（天线匹配、50 Ω 馈线）仍不在范围内，见 IOT-10。【经验】

## 来源

「打开核对」指打开原文核对了所引内容；「通读」指提取全文后读了相关章节；「检索摘要」指只看到搜索结果摘要。
- 临界长度 `TD < tr/3`、`L[in] < 2·tr[ns]`、`BW = 0.35/tr`、FR-4 约 6 in/ns：[Bogatin, *The Critical Length of a Transmission Line*, 2004](https://www.polarinstruments.com/support/cits/Critical_length.pdf)（Polar 存档，通读）。1/6 与「至多 1/3」：[Johnson & Graham, *High-Speed Signal Propagation* 节选](https://www.informit.com/articles/article.aspx?p=101149&seqNum=4)（打开核对）；[Siemens 博客 *Fundamentals of SI (Part 2)*, 2010](https://blogs.sw.siemens.com/electronic-systems-design/2010/05/03/fundamentals-of-si-part-2-transmission-lines/)（打开核对，含 165 ps/in）。
- USB 全速 / 高速上升时间、偏斜预算 100 ps ≈ 0.6 in、全速偏斜 1–5 ns、两层板共面 90 Ω 例子：[Altium, *Routing Requirements for a USB Interface on a 2-Layer PCB*](https://resources.altium.com/p/routing-requirements-usb-20-2-layer-pcb)（打开核对）。
- USB 2.0 90 Ω ±15 % / 45 Ω ±15 %、跨分割的后果与 ≤ 1 µF 缝合电容、换层地过孔 200 mil、不以电源平面为参考、等长绕线位置、5W 与 30 / 50 mil、离平面边缘 90 mil、不放测试点：[TI SLLA414A *High-Speed Layout Guidelines for Signal Conditioners and USB Hubs*](https://www.ti.com/lit/pdf/slla414)（2026-01 版，通读第 2.1、3.3–3.5、4.1–4.2 节）。
- 以太网 MDI 100 Ω ±10 %、< 2 in、50 / 20 mil，MII 50 Ω ±10 %、< 6 in：[TI SNLA387 *Ethernet PHY PCB Design Layout Checklist*](https://www.ti.com/lit/pdf/snla387)（2021-06，通读 MDI / MII 两节）。
- 嘉立创双面板不管控阻抗、±10 % / ±20 % 的含义、1 GHz 测试频率、阻抗计算工具入口：[嘉立创 PCB 阻抗设计说明](https://www.jlc.com/portal/server_guide_38565.html)（打开核对，2026-09-28 更新）；[阻抗神器使用说明](https://www.jlc.com/portal/server_guide_37381.html)（打开核对，2026-09-15 更新）；工具：[嘉立创阻抗计算](https://tools.jlc.com/jlcTools/index.html#/impedanceCalculatenew)（链接取自上述说明页，未打开工具本身）。
- 国际站：[JLCPCB Impedance Calculator](https://jlcpcb.com/pcb-impedance-calculator)、[使用指南](https://jlcpcb.com/help/article/user-guide-to-the-jlcpcb-impedance-calculator)（打开核对，2026-11-10 更新；NP-155F、外层仅 1 oz、阻焊 DK 3.8）；[JLCPCB PCB Capabilities](https://jlcpcb.com/capabilities/pcb-capabilities)（打开核对：阻抗管控用于 4 层及以上，标准公差 ±10 %）。
- 微带线宽为本文按 Hammerstad–Jensen 公式计算；IPC-2141 近似式在常用范围外误差可达数十 %、以 Hammerstad–Jensen 为基准的比较：[F4INX, *Microstrip formulas comparison*](https://f4inx.github.io/posts/microstrip-formulas-comparison.html)（打开核对）。
- 串联端接 `Rs = Z0 − Rout`、紧靠驱动端：[Johnson, *Driving-Point Impedance*](https://www.sigcon.com/Pubs/edn/DrivingImpedance.htm)（打开核对）；半幅台阶与中途负载：[Altium, *The Switching Behavior Of A Series-Terminated Transmission Line*](https://resources.altium.com/p/switching-behavior-series-terminated-transmission-line)（打开核对）；放在驱动端、需要时才加、用 IBIS 仿真取值：[Altium, *Calculating Series Termination Resistance Values*](https://resources.altium.com/p/calculating-series-termination-resistance-values-altium-designer)（打开核对）。
- 3W 保守、适用于较厚介质，串扰只在边沿发生、平行时最大：[Altium, *Crosstalk Analysis, Reduction, and Elimination Techniques*](https://resources.altium.com/p/crosstalk-elimination-techniques-in-altium-designer)（打开核对）。`1/(1+(s/h)²)` 只在 SI-List 讨论帖的检索摘要中见到，原帖无法打开。
- GPIO 速度档位与 EMI / 同时开关噪声：[ST AN4899](https://www.st.com/resource/en/application_note/an4899-stm32-gpio-configuration-for-hardware-settings-and-lowpower-consumption-stmicroelectronics.pdf)（检索摘要，未通读）。
- 抖动 SNR 公式及「孔径抖动与时钟抖动方和根」：[ADI MT-007](https://www.analog.com/media/en/training-seminars/tutorials/MT-007.pdf)（Rev.A，通读抖动一节）；Micron TN-41-13 / TN-40-40 只在检索摘要中见到（第三方镜像），列为待取资料。

### USB-C 正反插与完整信号路径

画完后从插座的实际接触焊盘一直追到收发器。分别追 A 面和 B 面的 D+、D−，列出合流处、保护器件各焊盘、串联元件两侧、主干和各支线。为每段记录测得的铜线长度、线宽线距、换层和参考地。单个两端点差分对的报告只覆盖表里对应的那一段。查明每条额外分支通向哪里，避免靠添加零欧电阻拆网来扩大报告的表面覆盖。按实际叠层向板厂核对阻抗。互连长度、DRC 与稳态仿真各有自己的验证范围，USB 高速枚举、双插向和眼图仍需样机验证。

### 集线器换型后的功能复核

原生布线多次卡在同一排焊盘时，可以比较另一种封装。换料后从新型号的订货号、芯片修订与封装重新查脚，将原需求逐项映射到新芯片。对每一路端口分别记录接插件、差分对、供电开关、开关控制和过流反馈。上游插拔、外部电源接入或拔出以及端口短路时，核对芯片实际获知的状态。操作系统看到的端口数另列，装了几个插座只能证明物理端口数。

例如 FE1.1S-BSOP28BCN 的 Rev. B、SSOP-28 符号将 12、13、28 脚列为 NC。核对该修订的原厂引脚图，早期修订的同名器件在这些位置有电源脚。该器件用 BUSJ 表示供电方式，PWRJ 与 OVCJ 分别用于成组电源开关和过流检测。将电源开关常开或仅点亮故障灯时，需核对主机是否仍能控制电源并获知过流。若产品要求系统只枚举两个下行口，手册给出了外部 EEPROM 的端口数字段；按产品要求记录配置内容、交付时是否已编程以及实际枚举的验证状态。[Terminus FE1.1s Rev. B12.4，第 5、8–10、15 页](https://datasheet.lcsc.com/lcsc/2303171730_Terminus-Tech-FE1-1S-BSOP28BCN_C9359.pdf)

从芯片的每个启用端口出发，按符号列出 D+、D− 各自连接的实际网名、串阻及插口。在四层或六层上给每段写成对的布线约束。Type-C A/B 两种插向分别量到控制器的铜线，列出偏斜、过孔、参考面和未耦合区段。绕开失败的排布时保留这些测量目标。某些控制器有两种供电接法，例如 FE1.1s Rev. B SSOP-28 使用外部 3.3 V 稳压器时，将实际输出接 21 脚 VD33F，并按手册第 8 页将 20 脚 VDD5 标为有意悬空。将 3.3 V 的 source 写为供电器件，同时核对稳压器接地、使能和得电条件。

晶振与主芯片配套选型时，对照控制器允许的频率、负载电容和最大 ESR，查订货号在该频率档的参数。FE1.1s SSOP-28 已集成反馈电阻及负载电容，手册要求 12 MHz、CL 16–20 pF、ESR 最大 50 Ω。[YXC C9002](https://www.lcsc.com/product-detail/C9002.html) 虽为 12 MHz、20 pF，其 YSX321SL 系列在 12–15 MHz 档为最大 80 Ω；这个订货号不能保证覆盖控制器要求。照搬另一种 MCU 的两颗外接 20 pF 电容，还会改变有效负载。若输入为有源时钟，则按手册另一种接法单独核对。

### USB 下行端口的热插拔

从每个下行插口的 VBUS 焊盘和 GND 焊盘出发，列出开关输出侧直接跨接的电容、容值、公差与 ESR。两个插口共用铜网时，同一颗电容只计一次。独立开关将输出隔开时，分别记录有效容量。按 [USB 2.0 §7.2.4.1](https://www.usb.org/document-library/usb-20-specification) 复核每个集线器下游侧至少 120 µF 低 ESR 旁路。[TI TPS2553 的 USB 典型应用图](https://www.ti.com/lit/ds/symlink/tps2553.pdf) 标明了这颗电容位于开关输出侧。电源入口的大电容通过开关、线阻向端口供电，需用对应阻抗计算它对瞬态的贡献。

例如两个独立 USB-A 各装 10 µF 和 100 nF，在两组插口上得到的标称总量只有 20.2 µF。验证时让一个端口带额定负载，在另一个热插入设备，记录前者 VBUS 最低值、后者浪涌与两口使能状态，再交换端口。直流工作点只验证持续带载。若外部供电可拔除，再检查主机仍连接、外电消失时芯片报告的供电方式、端口实际供电与反灌路径。
