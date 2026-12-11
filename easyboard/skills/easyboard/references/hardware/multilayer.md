# 多层板设计与核对

先按接口、负载和装配条件决定层数，再把关键网络要走的层和参考地定下来。通用信号原理见 [信号完整性](signal-integrity.md)，EasyBoard 可执行的层分配及线宽规则见 [多层板规则](../layout-rules.md#多层板规格-boardlayers468)。以下 L1、L2 等均按板厂物理顺序从顶到底编号。按接口找已公开板卡的实际工程和层数证据时查 [立创多层板案例](lckfb-multilayer-cases.md)。

## ML-01 按板子需要选 2、4、6 或 8 层

| 层数 | 用在什么情况下 | EasyBoard 的分配 |
| --- | --- | --- |
| 2 | 密度低、关键回流能连续，板厂的双层工艺满足要求 | 顶底可走线，优先保留底层地 |
| 4 | 外层足够布线，希望顶底信号各有近邻参考地 | L1/L4 走线，L2/L3 为 GND。USB 2.0 HS 可用已收录四层生产叠层 |
| 6 | 需要两层额外信号通道，外层仍要保留各自参考地 | L1/L3/L4/L6 走线，L2/L5 为 GND。L3/L4 之间缺独立屏蔽面，检查高速长距离上下重叠 |
| 8 | 需要给内层信号加屏蔽，或需要保留更多连续参考地 | L1/L3/L6/L8 走线，L2/L4/L5/L7 为 GND。板厂生产截面需确认 |

层数由布线密度、封装扇出和回流共同决定。六层与八层的层数增加可以用来多放参考地。封装需要细间距孔、盲孔或背钻时，在设计前对照器件指南及板厂工艺，判断现有通孔路径能否实现。EasyBoard 的自动换层使用通孔。层数取舍属于工程判断。【经验】 [TI 高速布局 §§3.6–3.9](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=11) · [JLCPCB 制造能力](https://jlcpcb.com/capabilities/pcb-capabilities/)

## ML-02 整理生产叠层，再计算阻抗

1. 从器件手册取得接口类型、目标阻抗、允许偏斜和最大走线限制。整条路径列出信号层、相邻参考层、走线类型（外层微带、同层共面或内层带状线）、是否换层。
2. 选板厂和生产叠层编号，按信号层取压合后的介质厚度、介电常数、成品铜厚、阻焊，并区分板厂的基底线宽与顶宽。内层模型要输入上下参考层及到两面的介质距离。差分按铜边到铜边的间距计算，共面结构还要输入到同层地的间距。
3. 用该截面算出线宽与间距，然后对照该工艺的线宽、线隙和制造公差，确认关键路径排得下。对受控阻抗网络，发版时将目标值、允许公差、层号、参考层、线宽、线距、叠层编号一起交给板厂。【手册】 [嘉立创层压结构查询](https://www.jlc.com/portal/server_guide_36372.html) · [阻抗设计说明](https://www.jlc.com/portal/server_guide_38565.html) · [JLCPCB 计算器参数](https://jlcpcb.com/help/article/user-guide-to-the-jlcpcb-impedance-calculator)

目前 `easyboard fab 4`、`easyboard fab 6` 中的四层 JLC04161H-7628 和六层 JLC06161H-3313 有 USB 2.0 HS 外层微带的专项记录。仓库设计说明中的 11/8 mil 与 6.7/12 mil 来自各自叠层和二维矩形铜截面估算。JLCPCB 计算器指南还给出了 1.6 mil 外层成品铜和线宽梯形修正参数，生产确认时按订单工艺计算。八层公开示例提到 JLC08161H-3313，文章只给了铜层用途和铜厚，生产阻抗仍需从订单拿齐逐层介质、材料与公差。 [JLCPCB 计算器参数](https://jlcpcb.com/help/article/user-guide-to-the-jlcpcb-impedance-calculator) · [JLCPCB 八层示例](https://jlcpcb.com/blog/multilayer-pcb-design-guidelines)

## ML-03 沿关键网络检查实际回流

- 先在计划中指定关键线一路使用的参考地，再看实际覆铜。逐段检查地缝、板边、槽孔和连续过孔避空，过孔阵列的避空可能连成狭长缺口。差分两根线也需要连续参考。混合信号优先按功能分区，将开关电源、数字时钟和模拟前端的回路放在各自区域，保持完整低阻抗地。器件要求的分地或隔离按其参考设计实现。【手册】 [TI SPRAAR7J §2.4](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=6) · [TI SLVA959B §3.2.2](https://www.ti.com/lit/pdf/slva959#page=15) · [ADI AN-1142](https://www.analog.com/en/resources/app-notes/an-1142.html)
- 优先同层布关键线。换层前后参考层都属于同一个 GND 时，用邻近地孔连接两片参考地，差分的信号孔、地孔和扇出尽量成对对称。查看地孔是否实际连上两片铜，连在同一网络或图上挨着只能提供部分证据。TI 对此类接口给了 200 mil 的中心距上限建议，具体接口或器件的更严要求优先。跨不同电位或隔离边界要用相应器件的回流方案评估，避免用地孔直接连通。【手册】 [TI SPRAAR7J §2.4](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=8)
- 换到内层时，检查通孔未用的一段孔壁。它会形成残桩，其影响取决于长度、接口边沿和通道预算。器件指南要求短残桩、背钻或特定孔型时，另行确定制造与验证方案。检查两线的有效路径和对内偏斜，内外层混走时按各层传播延时核对，几何等长只是其中一项。【手册】 [TI SPRAAR7J §§2.3、3.6–3.9](https://www.ti.com/lit/an/spraar7j/spraar7j.pdf#page=11)

## ML-04 电源先核算完整回路

- 在 `netProps` 写清来源、最大设计电流及必要的持续电流。对外承诺的负载用 `externalLoadMa` 进入直流仿真。沿入口到负载再回到电源，找实际最窄铜颈、热焊盘辐条和换层孔，结合最低输入、压降、温升和孔壁镀铜核对。几个并联过孔的分流受入口位置和铜面阻抗影响。【手册】 [TI SLVA959B §§3、6.3.2](https://www.ti.com/lit/pdf/slva959)
- 内层计算用成品铜厚。嘉立创标准资料给出标称 0.5 oz 内层成品约 15.2 µm。等宽等长时，直流电阻与铜厚成反比，最窄截面优先查。EasyBoard 用 IPC-2221 近似把内层承载不足的网络限制在外层。最终大电流设计按成品铜、热环境和实测核温升。【手册】 [JLCPCB 标准层压结构](https://jlcpcb.com/help/article/multi-layer-pcb-standard-laminated-structures)
- 去耦按芯片推荐值与布局，让电源脚、去耦电容及参考地的环路短。负载有快速阶跃时，从允许纹波和负载变化量得到近似电源分配网络（PDN）目标阻抗 `Z ≈ ΔV / ΔI`，再按频段考虑电容、过孔和铜面寄生。直流电源仿真覆盖的是所加工况，动态纹波用负载阶跃测量。【公式】【手册】 [ADI AN-1142 电源去耦](https://www.analog.com/en/resources/app-notes/an-1142.html)

## ML-05 空白内层、铺铜与成品板厚

逐层读 Gerber 时，D01 表示绘制走线或铜区轮廓，D03 可能只有通孔焊盘和过孔铜环。内层只有 D03 时，报告为未走线、未铺铜。若默认 6 层布完发现 L3/L4 都空，层数可选的项目先比较 4 层。层数固定时，核对板厂接受的最低铜覆盖及压合后板厚，尤其是金手指、卡槽和装配公差敏感部位。若补铜，先确定高速线截面和禁布区，再让板厂确认补铜位置、对称性和厚度。保持阻抗线设计采用的同层铜退让。【手册】 [JLCPCB 内层覆铜率和板厚](https://jlcpcb.com/help/article/inner-layer-copper-coverage-pcb) · [JLCPCB 空白区域铺铜说明](https://jlcpcb.com/blog/the-importance-of-copper-pour-in-empty-areas)

## ML-06 按接口找最相关的资料

| 场景 | 设计前记下的项目 | 原始资料 |
| --- | --- | --- |
| USB-C 仅供电 | VBUS、全部电源地、CC1/CC2 和负载。同一接口没有 D+/D− 数据网络时，验证供电功能 | [连接器知识](connectors.md) |
| USB 2.0 HS | D+/D−、PHY 约束、90 Ω 差分目标、线长差、扇出、换层与地孔 | [TI SLLA414A §§2.1、3.3–3.5](https://www.ti.com/lit/pdf/slla414) · [USB-IF 电气测试](https://usb.org/document-library/usb-20-electrical-compliance-test-specification) |
| Ethernet | 区分 PHY 到磁性器件的 MDI 和 MCU/SoC 侧 MII/RGMII，按该 PHY 核对线阻抗、时序与磁性器件禁布区域 | [TI SNLA387 §§2](https://www.ti.com/lit/an/snla387/snla387.pdf#page=2) |
| DDR/LPDDR | 控制器与存储器型号、允许拓扑、分组时序、层分配、端接、训练和厂商验证用例 | [TI AM62x/AM62Lx DDR 指南](https://www.ti.com/lit/pdf/sprad06) |
| ADC / 开关电源 | 敏感输入、时钟及开关回路的物理区域，供电负载阶跃和参考地 | [ADI AN-1142](https://www.analog.com/en/resources/app-notes/an-1142.html) · [TI SLVA959B](https://www.ti.com/lit/pdf/slva959) |

EasyBoard 当前的受控差分自动布线和回读核对覆盖已收录四层、六层叠层上的 USB 2.0 HS 外层微带。表中的其他接口用于选资料、定约束与独立评审。接口限制按各器件和测试文件提取。【手册】【标准】

## ML-07 从计划到发版按证据核对

| 阶段 | 找哪里 | 可以确认的内容 |
| --- | --- | --- |
| 方案 / 离线 | `easyboard fab`、`easyboard plan`、`routing_plan.json` | 生产叠层候选、规划的信号层和参考地、内层载流限制 |
| EDA 回读 | `pcb_stackup`、`pcb_route` 或 `pcb_reroute` 的 `routed` / `fills`、`pcb_stitch` | 实际铜层、实际走线和已生成的参考铜皮、最终 DRC。按物理层顺序映射，EDA 层 ID 15 开始对应 L2 |
| 差分回读 | `differential_check`，发版目录 `impedance.json` | 声明差分对几何与沿线参考地、换层回流、叠层读回提示。对照生产截面解释结果 |
| 本地发版 | `release.json` 和实际 Gerber/钻孔 | 逐层确认铜文件、未走线或铺铜的内层、参考地的实际铜皮，检查层序、板框、孔属性及发版来源 |
| 板厂与样板 | 板厂生产叠层确认、每条受控截面的 coupon TDR、实际板卡电气测试 | coupon 验证该批受控几何。实际链路的孔、连接器、端接和发射质量由板级信号测试覆盖；USB 2.0 HS 按 USB-IF 的测试条件和夹具验证 |

多层评审记录关键网络、起止器件、实际层序、参考层、换层点、遇到的铜皮缺口和待测条件。四层、六层供电板实跑已验证布线和逐层发版。六层实例的两个内层信号层保留通孔铜环，未走线、未铺铜。内层受控阻抗和实物测试仍需单独取证。【手册】【标准】 [板厂 Gerber 文件指南](https://jlcpcb.com/help/article/gerber-files-preparation) · [JLCPCB coupon TDR](https://jlcpcb.com/blog/pcb-impedance-testing) · [USB-IF 测试流程](https://www.usb.org/usb2)


### 已通过 DRC 的差分走廊仍有同层覆铜

查看 `differential_check` 的 `worstGapAt` 和 `coplanarPours`。前者给出线距偏差最大处的信号、层和毫米坐标，后者列出实际覆铜网络、取样位置和受影响点数。在板上区分焊盘扇出与长并行段，先处理电阻或保护器件的成对摆放。若大电流网的远端焊盘把顶层电源铜皮拉过了信号走廊，可以用 `pourAnchors` 指明需要铜皮的本地电流路径，再核对远端支路的铜宽、过孔、满载压降和热余量。保留相邻内层的连续参考地。改变同层地铜也会改变非共面微带截面。


保护器件的连接方式要回到完整料号的原厂图。以 [ST USBLC6-2SC6 的功能图和布局示例](https://www.st.com/content/st_com/en/technical-documents/DS4260.html)为例，1/6 对应同一 I/O 通道，3/4 对应另一通道。按封装朝向组织进入、离开的数据线，缩短接地路径；其他厂家的同名器件逐个核实。USB-C 的重复触点在座旁汇合，分别测两种插向到收发器的路径，并量同一网络剩余分支。[TI TUSB322I 的 USB 2.0 布局示例](https://www.ti.com/lit/ds/symlink/tusb322i.pdf)给出了该参考设计的插座短支线要求。不要将款式名当成内部已短接的证据，也不要把所有通道的允许支线都定成一个器件的数值。


**封装内的直通连接要单列。** 有些保护阵列在封装内部把两个外部引脚连在同一 I/O 通道。如果选用这种走法，先用订货号对应的原厂功能图核实两端，再将连接器至入口焊盘、出口焊盘至下一级分别布成成对区段。对于封装内部已连接、裸板无需再短接的两个引脚，可分别命名两侧 PCB 网络，并在原理图标注通道关系。逐段测裸板铜线，把器件内部单列为有数据手册依据的连接。不要为改变网络名额外加跳线。若器件仅有一个信号焊盘，可让主线实际经过该焊盘，或按器件手册核算实际分支。没有内部直通依据的器件保留真实外部连接。

**接口电源与异网焊盘反复报间距时，先定位出线口。** 从原生 DRC 取两件铜图元、所在层和最小铜距，在同版板图上定位实际焊盘、槽孔和出线段。间距为零时按铜重叠处理。先保留已达标的数据对与芯片去耦路径，在局部比较从焊盘另一侧引出、移动过孔或调整相邻器件能否给电源主干让路。若封装出口需要短段缩窄，按该段实际长度、铜厚和满载电流复算压降与温升，再接回主干。布完并重铺后，用同一组端点复量两个插向的偏斜与过孔数、受影响电源脚到去耦电容的铜长与过孔数，同时复查该处原生间距。若整体重排，以上路径都从新板读回。

**翻转 USB-C 插头后重新量一遍。** 对使用 A6/B6（D+）、A7/B7（D−）编号的 USB 2.0 母座，执行 `easyboard trace-usb-c 运行目录 J1 ESD1.1 ESD1.3`。末两项换成这块板上下一器件的实际 D+、D− 焊盘。先看同极触点之间的两段短接线，再看 A 面和 B 面各自到下一器件的铜长、过孔数及另一触点的支线长度。[USB-IF Type-C 2.0 §3.5](https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019_0.pdf) 和 [ST AN4871](https://www.st.com/resource/en/application_note/dm00294046-usb-type-c-protection-and-filtering-stmicroelectronics.pdf) 给出的 3.5 mm 是母座同极触点的短接线建议上限。厂商有更严要求时按具体器件设计。这个数值不能用作保护支线或两线长度差的限值。程序报告焊盘边缘间的平面铜长；两线换层次数不同须另查过孔和回流。再沿保护阵列及串阻以后的各段查到控制器，最后核对同版本制板文件。
