# EasyBoard 布线风格与布线规范参考

> 适用范围：两层 FR-4 板，小型 MCU、低速数字、全速/高速 USB 这类板卡，在嘉立创EDA专业版中设计，由嘉立创（JLCPCB）制造。整理日期：2026-12-06。
> 四层及以上的板子有整板内层地，本文「底层留作地」「保留 75 % 地」「栅格地」等针对两层板的建议不适用；多层板的层分配与内层线宽见 layout-rules.md 的「多层板」一节。
>
> 标注约定：方括号 [n] 指第 5 节的来源编号。**【分歧】** 表示来源之间结论不一致；**【未核实】** 表示只看到二手转述或检索摘要，没能打开原文；**【推导】** 表示本文根据来源数据做的计算或推理，不是来源原话。

---

## 0. 核心结论

1. **拐角形状对小型 MCU 板的信号完整性几乎没有影响。** Johnson 估算，8 mil、50 Ω FR-4 走线的直角拐角约有 0.012 pF 过剩电容、约 1 ps 延迟，在 2 Gbps 以内的数字设计中都能正常工作，通常只有微波或 10 Gbps 级串行链路才需要关注 [1]。Bogatin 给出拐角过剩电容约为 1.7 fF/mil × 线宽：5 mil 线大约到 70 GHz 才有影响，20 mil 线在 25 GHz 以下可视为"透明"，120 mil 宽的微波线约 5 GHz 起开始可见 [2]。用 125 ps 上升沿的 TDR 测不出直角带来的阻抗变化 [3]。
2. **在两层板上，决定信号完整性和 EMI 的是底层地是否完整、信号是否跨越地缝，而不是拐角角度** [21][24][27][28]。所以"层方向策略"（顶层横、底层竖）对电气性能的影响，远大于"拐角用 90° 还是 45°"。
3. **"直角就是酸阱"基本是过时说法。** 但锐角（小于 90°）夹角，以及走线和焊盘之间的狭窄楔形缝，仍然是可制造性（DFM）需要检查的地方 [7][9][10][11]。
4. **直角不会降低载流能力。** 2023 年的破坏性试验显示，直线、45° 和 90° 走线能承受的最大电流没有大的差别 [5]。
5. **直角的实际代价是走线更长、更占面积** [4]，以及评审观感差，这一点主要来自行业审美惯例 [6][8]。

## 0.5 EasyBoard 采用的方案（与用户确定，2026-12-06）

自动方案可用 `easyboard plan` 离线复现。设计者也可以按需求选择原生局部布线或自主规划路径，保留实际铜层复核。以下介绍自动方案。

1. **排布先为直连让路（P7）。** 去耦电容的电源焊盘与芯片 VDD 引脚、限流电阻与 LED、上拉 / 下拉电阻与芯片引脚、
   稳压器滤波电容与对应引脚，放在同一水平线或竖直线上；被挡住时只沿外法向后退，或换到焊盘的侧边，仍保持对齐。
2. **直连（design/direct_route.py）。** 能横平竖直就一条直线；近似对齐（一方中心线穿过对方焊盘铜皮）也走直线；
   不行再走 45° 夹角（直—斜、斜—直、直—斜—直、倒角 L），**斜段超过 1 mm 的形状不用**（避免整段长斜线）。
   每段与其他网络铜皮保持 8 mil（编辑器默认规则：线到焊盘 0.152 mm、到覆铜 0.254 mm、到板边 0.3 mm）。
3. **地。** 底层整板地；贴片地焊盘就近打 0.3/0.6 mm 过孔，过孔避开直连线；每个去耦电容就近打地孔（第 3.3 节 ADI / TI 的做法）。
4. **电源。** 多路电源时顶层按电源域分区铺铜，电源网络先由覆铜连通，引擎不布；DRC 报「未连接」才由引擎补线。
   这样底层几乎只剩地（第 0 节第 2 条、第 3.3 节「保留 ≥75% 地」）。
5. **剩余连接交给编辑器布线引擎**，按所选风格完成，保留直连线；布线后读回走线，核对直连线段全部保留，DRC 为 0。

### 走线形状验收

1. 先保证路径的线宽、铜间距、回流与器件出线空间。优先一段直线。必须绕行时选择转角最少的 45° 路径，相邻共线段合并。横线过渡到竖线时，中间用一段清晰的 45° 倒角，同一条铜线的连续段禁止直接折成 90°。焊盘出入口优先用 45°，连接器按所需的焊盘长边或机械方向扇出。
2. 布完读 `pcb_route` 或 `pcb_reroute` 的实际铜线，沿每个铜层检查串联折点。T 分支按支路连接复核，换层按过孔和回流复核。差分对同时保持线宽、线距和长度约束。DRC 与走线形状分别验收。
3. 同向重复的短台阶在间距允许时合并为一次 45° 转接，保留线宽、端点和所有同网接点。EasyBoard 对 `chamfer45` 和 `free45` 回读并尝试合并，改写后重铺铜并复查 DRC。`routing.md` 列出剩余台阶。评审发现直角或仍有台阶时记录网络、铜层和坐标，调整出线通道或局部路径后重验实际铜线与 DRC。

实测（stm32-ldo，20×42 mm 两层板）：直连 14 条（直线 11），信号过孔由 15 个降到 3 个，横竖走线占比 0.93，DRC 0。

风格默认值：用户偏好「直线 + 45° 拐角」，默认 `chamfer45`。下文研究结论推荐 `free45`（走线最短、过孔最少），
作为可选项告诉用户；由于直连与电源覆铜已经承担了大部分连接，两者在小板上的差别主要在剩余几根信号线上。

---

## 1. 四种布线风格对比

EasyBoard 提供的四种风格与嘉立创EDA专业版拐角模式的对应关系：嘉立创EDA专业版支持 45°、90°、圆弧 45°、圆弧 90°、圆弧自由角度、线条自由角度六种拐角模式，布线时按 L 键切换 [51]。free45 和 chamfer45 对应 45° 模式，orthogonal 和 free90 对应 90° 模式。层方向约束是 EasyBoard 自己加的策略，不是 EDA 的拐角模式。

| 风格 | 外观与可审查性 | 走线长度与过孔 | 信号完整性影响（注明在多高频率/上升时间下才显著） | 可制造性 | 适用场景 |
|---|---|---|---|---|---|
| **orthogonal**<br>直线 + 90° 拐角，顶层横向、底层竖向 | 网格化、规整，方向固定，容易沿网格逐线追踪。缺点是满板 90° 拐角在评审者眼里显得像早期手工板。行业偏好 45° 主要出于审美惯例 [6][8]，部分板厂和设计指南仍写着"避免直角、只用 45°" [13]，评审时可能被指出来。 | **最长，过孔最多。** 曼哈顿路径在 45° 方向上是直线距离的 √2 倍，最多长约 41%【推导】。层方向固定后，"每个网络交叉处都要通过过孔换层" [17]。全贴片板上，两个顶层焊盘之间只要有竖向分量，通常就要 2 个过孔【推导】。每个多余的过孔都是一个可能失效的钻孔和镀铜孔壁 [47]。直插（DIP/THT）为主的板引脚本来就贯穿两层，过孔代价小，所以这种布线常见于 DIP 板 [19]。 | **拐角本身：** 上升沿不快于约 100 ps、速率在 2 Gbps 以内时可以忽略 [1][3]，对 MCU 板没有影响。**真正的风险在回流：** 底层大量竖线把底层铺地切成竖条，顶层横向信号每跨过一条底层走线，就跨过一次"地缝"，回流被迫绕行，环路面积和电感变大，辐射增加 [24][27]。高频（约 MHz 以上）回流集中在走线正下方 [26]，所以时钟、USB 这类信号影响最明显。配合**栅格地**可以缓解：用顶层和底层互相垂直的地线组成网格，交点打过孔。All About Circuits 引用 Ott 著作中的研究，栅格地比单点接地辐射低约 7 dB，适用于约 10 MHz 以下，更高频率应使用地平面 [22]。 | 现代板厂做 90° 拐角没有问题 [6][7][9]。T 形接点或焊盘出线处若形成锐角，仍需清理 [9][10]。过孔多，要满足嘉立创过孔规则：孔径 ≥0.3 mm 为标准孔，不加价 [41]。 | 低速（约 10 MHz 以下）、直插为主、没有高速 USB 或射频的板，以及教学和手工布线场景 [19][20]。需要配合栅格地或大量地缝合过孔。含 USB 差分、晶振、开关电源大电流环路的板不宜直接使用，除非先手工布好这些关键网络并锁定 [18][47]。 |
| **chamfer45**<br>直线 + 45° 倒角，保持层方向 | 和 orthogonal 一样规整、易追踪，同时符合"45° 拐角"的行业惯例，评审接受度最高 [8][13]。 | 与 orthogonal 基本相同。倒角每个拐角只省下很小一段长度，过孔数量相同【推导】。 | 拐角电容比 90° 略小，但在 MCU 速率下两者都可以忽略 [1][2]。回流和地平面被切割的问题与 orthogonal **完全相同** [24]。倒角改善的是外观，修复不了回流。 | 最保守的选择，避开所有关于直角的争论 [13]。仍需检查焊盘出线处的锐角 [9]。 | 想要规整网格外观、又要符合 45° 惯例的低速两层板，直插板，以及需要人工逐线审查的场合。 |
| **free45**<br>不限层方向的 45°（八方向）布线 | 业界主流默认风格，EDA 软件一般都提供强制 45° 的模式 [13]。走线紧凑、观感专业。两层上都可能出现任意方向的走线，逐线审查比网格化风格略难。 | **最短，过孔最少。** 八方向路径最多只比直线距离长约 8%（出现在 22.5° 方向）【推导】。不强制换层。Altium 认为，避免直角至今仍成立的实际理由就是直角路径更长、更占空间 [4]。 | 拐角影响同上，可以忽略 [1][2][3]。关键在于**能否把底层留给地**：如果布线时优先用顶层、底层只走短跳线，底层地可以保持大面积完整。ADI 建议双面板的地层至少保留 75% [28]，乐鑫建议两层板底层走线尽量少 [45]。如果不加约束，底层走线方向杂乱，地平面会被切出不规则的孤岛和细颈，比 orthogonal 更难评估【推导，依据 [28] 对孤岛和细颈的告诫】。 | 45° 拐角没有争议。自动布线器在走线与焊盘、走线与走线的 T 形接点处可能生成锐角，需要清理 [9][49]。 | 研究推荐的默认风格（EasyBoard 按用户偏好默认 chamfer45，free45 可选）。适合贴片为主的 MCU 板，以及带 USB、晶振的板。配合"顶层优先、底层留作完整地"的策略使用。 |
| **free90**<br>不限层方向的 90°（只有横线和竖线） | 全是直角，评审观感最差，同样是审美惯例的问题 [6][8]。也没有层方向带来的规整性。 | 长度与 orthogonal 相同，最多长约 41%【推导】。不强制换层，所以过孔比 orthogonal 少。路径更长、更占空间 [4]。 | 拐角本身可以忽略 [1][3]。走线更长，插入损耗略高：Altium 的仿真中，插入损耗随长度变化而不随拐角几何变化，90° 路径最长、损耗也最大 [3]。地平面的影响取决于底层走线多少，与 free45 相同。 | 现代板厂可以做 [7][9]，载流不受影响 [5]。部分装配厂会对锐角或直角提出修改意见 [9]。 | 很少是最佳选择。可用于和旧设计风格保持一致，或纯低速、直流板的快速原型。 |

### 1.1 给用户的说明（每种风格一两句话）

- **orthogonal（顶横底竖 + 直角）：** 规整，容易逐线检查，适合低速和直插板。代价是过孔最多、走线最长，底层竖线会把地平面切成条，影响时钟和 USB 等信号的回流。直角在电气和现代制造上都不是问题，只是外观不符合行业惯例。
- **chamfer45（顶横底竖 + 45° 倒角）：** 与正交风格一样规整，拐角改成 45°，最符合评审习惯。电气上和直角没有可测差别，过孔数量和地平面被切割的问题也和正交风格相同。
- **free45（自由 45°）：** 研究推荐的默认（EasyBoard 默认 chamfer45，见 0.5 节）。走线最短、过孔最少、外观专业。配合"顶层优先、底层留作完整地"，在两层板上能得到最好的回流和 EMI 表现。需要清理自动布线产生的锐角。
- **free90（自由直角）：** 能用，但通常不推荐。电气、制造和载流都没有问题，只是走线更长、更占面积，外观像早期手工板，评审时容易被质疑。

### 1.2 拐角影响的量化数据

| 来源 | 条件 | 结论 |
|---|---|---|
| Johnson, EDN 2000 [1] | 8 mil、50 Ω FR-4 走线 | 过剩电容约 0.012 pF，延迟约 1 ps，不到 100 ps 上升沿的 1%。2 Gbps 以内的数字设计没有问题；微波或 10 Gbps 级链路才需要关注。 |
| Bogatin, SIJ 2021 [2] | 过剩电容约 1.7 fF/mil × 线宽 | 5 mil 线约 8.5 fF，约 70 GHz 以内无明显影响；20 mil 线约 34 fF，25 GHz 以下"透明"（以回波损耗 -15 dB 为界）；120 mil 线约 0.2 pF，约 5 GHz 起可见，10 GHz 时回波损耗约 -10 dB。多个周期性排列的拐角可能产生谐振。 |
| Altium / Knack [3] | 16 层测试板，125 ps TDR；另一块 UMR 测试板用 18 ps 上升沿 | 测不出直角带来的阻抗变化。Bogatin 用 20 ps 上升沿测 20.5 mil 线，阻抗下陷约 5 Ω [2][3]。 |
| Altium / Peterson 仿真 [3][4] | 单端 50 Ω：直角、两个 45°、圆弧三种拐角 | 回波损耗没有实质差异。100 Ω 差分对约到 80 GHz 都正常，之后直角处偏差约 3 Ω。 |
| NextPCB（中文业界流传的分析）[14] | 4 mil、50 Ω、εr = 4.3 | 拐角电容 0.0101 pF，上升时间变化约 0.556 ps，可以忽略；结论是 GHz 以下难以测出，10 GHz 以上的射频设计才需要关注。 |

【推导】两层 1.6 mm 板上，50 Ω 微带线宽约 110 mil [53]。按 Bogatin 的数据，这么宽的线拐角在约 5 GHz 起才可见 [2]，远高于 MCU 板的信号频率。普通 MCU 信号线宽 0.2–0.25 mm（8–10 mil），拐角电容约 15–17 fF。按 T = 2.2·C·Z0/2 估算（Z0 = 50 Ω），上升沿只增加约 1 ps [14]。

### 1.3 关于圆弧走线（嘉立创EDA支持圆弧模式 [51]）

- 在 MCU 速率下，圆弧和 45° 没有可测差别 [3]。圆弧适合绕开圆形障碍（例如 BGA 焊球）[4]，在射频和天线设计中也有意义。
- Gerber 规范支持圆弧插补（G02/G03）[54]，但有些下游查看器和 DFM 工具处理圆弧有问题，因此部分 CAM 软件默认不输出圆弧 [16]。
- 有论坛用户反映，圆弧占用额外面积，45° 更方便排平行线，圆弧还会让推挤布线功能受限。【未核实】这些说法来自 electrical.codidact.com 的论坛帖，原页面无法打开，只看到检索摘要。
- 嘉立创EDA的"线条自由角度"模式就是任意角度布线，不属于 EasyBoard 的四种风格。Altium 认为它的价值在于减少等长绕线和过孔、方便 BGA 或旋转元件出线、适合圆形板；用于差分对时必须保持对称、一致的耦合 [15]。对小型两层 MCU 板，它的收益有限。
- 无论选哪种风格，**高速差分对都应避免急弯**。TI 要求高速差分信号尽量不弯折，必须弯折时夹角大于 135° [27]。所以 USB 差分对应该用 45° 或圆弧，不用 90°。

### 1.4 对 EasyBoard 的实现建议【推导】

- 风格只作用于普通信号。差分对、晶振、电源大电流网络先按第 3 节规则手工布线或用专门策略处理，再锁定 [18][47]。
- 对 orthogonal 和 chamfer45，建议把层方向做成"偏好"而不是"硬约束"：焊盘出线和短跳线可以违反方向。同时提示用户：底层地会被切割，建议生成栅格地或增加缝合过孔 [21][22]。
- 对 free45 和 free90，建议默认"顶层优先"，并限制底层走线的长度和数量，以保住底层地的完整性 [28][45]。

---

## 2. 误区与事实

| # | 常见说法（误区） | 事实 | 来源 |
|---|---|---|---|
| 1 | 90° 拐角会造成明显反射 | 拐角只相当于约 1.7 fF/mil × 线宽的小电容 [2]。8 mil 线约 0.012 pF、1 ps [1]。125 ps 上升沿的 TDR 测不出来 [3]。只有很宽的线在 GHz 以上才显著，例如 120 mil 线约 5 GHz 起可见 [2]。**【分歧】** 中文业界流传的分析一边算出 0.0101 pF、0.556 ps 可以忽略，一边又说"直角使阻抗变化 7%–20%" [14]。后一个数字与 TDR 实测不符（125 ps 测不出 [3]；20 ps、20.5 mil 线约 5 Ω 下陷，约 10% [2]），应以实测为准。 | [1][2][3][14] |
| 2 | 直角像天线，会增加 EMI | Johnson 认为拐角尺寸太小，不会明显增加远场辐射 [1]。Altium 没找到"拐角形成谐振腔强烈辐射"的文献支持 [4]。Brooks 1998 年的测试报告未见 EMI 问题 [3]。EEVblog 讨论中也有成员承认自己之前的射频说法是错的 [8]。**【未核实】** Brooks 原文无法打开，只看到转述。 | [1][3][4][8] |
| 3 | 直角处电流"堆积"，会过热、降低载流 | Elliot & Brown 2023 年的破坏性测试发现，直线、45°、90° 走线的最大耐受电流没有大的差别 [5]。Altium 转述的 Croes 等 2013 年电迁移研究，也没有发现直角比 45° 或圆弧更严重 [4]。Hackaday 指出直角对电阻几乎没有影响 [6]。**【分歧/补充】** 同一研究还发现，45° 弯折比 90° **更容易**在弯折处失效，带弯折的走线也比直线更早失效 [5]，所以"45° 更可靠"同样缺少实验支持。这是过流熔断级别的试验，正常设计余量下不构成问题【推导】。Altium 承认尖角附近电流密度会升高，但没见到它增加 EMI 的有力证据 [4]。 | [4][5][6] |
| 4 | 90° 拐角就是酸阱，会被蚀断 | 酸阱的本质是狭小、几乎封闭的区域让蚀刻液滞留，尖角只是代理指标 [11]。真正有风险的几何是锐角（小于 90°）夹角，例如走线以锐角接入焊盘或形成 T 形接点 [9][10]。EEVblog 多名成员认为这对标准板已经不是问题，"用 JLC 5 mil 以上的间距就不会有问题" [7]。SE 上的回答也称，好的板厂能处理任何不违反线宽规则的角度 [9]。**【分歧】** ① Altium 称"现在用碱性蚀刻，所以没有酸阱了" [12]，这个理由不严谨，Altium 另一篇文章的说法是新的蚀刻添加剂有帮助 [4]。② 一篇 2022 年的 Cadence 文章称直角外角会被蚀窄，甚至蚀刻不净造成短路。**【未核实】** 只看到检索摘要，正文未能读取。③ EEVblog 2013 年的帖子里有成员认为细线加厚铜时仍有问题 [8]。④ 有美国装配厂仍会要求修改锐角 [9]。**结论：90° 可以用，锐角要清理。** | [4][7][8][9][10][11][12] |
| 5 | 45° 是制造或电气上的必需 | 主要是审美和惯例，Hackaday 原话是"simply due to aesthetic convention" [6]；另一个理由是路径更短 [4]。Sierra Circuits 等仍推荐只用 45° [13]。 | [4][6][13] |
| 6 | 圆弧走线信号更好、更专业 | 在 MCU 速率下，圆弧和 45° 没有可测差别 [3]。圆弧的用途见 1.3 节。 | [3][4][16] |
| 7 | 两层板"顶横底竖"一定是好做法 | 这是提高布通率的经典策略：Altium 建议外层设为横向和竖向 [18][55]，一面横走，另一面就竖走 [17]，北大课程讲义也这样要求 [20]。但"每个网络交叉处都要过孔" [17]，信号走在地层上会干扰另一面走线的回流 [21]。Altium 认为正交布线"不是信号完整性的解药"，只有两个信号层之间隔着地平面时才真正有效 [25]，而两层板恰好没有这一层。它适合低速板并配合栅格地 [19][22]。 | [17][18][19][20][21][22][25] |
| 8 | 自动布线过了 DRC 就能用 | DRC 只检查你启用的规则，不等于可制造 [48]。自动布线器不检查回流路径和去耦环路 [47]。ADI 称自动布线在混合信号板上"通常会导致布局灾难" [28]。EEVblog 的 Dave Jones 甚至劝初学者不要用自动布线器 [50]。 | [28][47][48][50] |
| 9 | 3W 规则是控制串扰的通用标准 | 3W 规则指线间距至少为线宽的 3 倍，只是经验法则。Altium 称它"非常保守"，适用于介质较厚的场合；串扰更取决于走线到参考平面的距离，以及平行走线的长度 [42]。【推导】两层 1.6 mm 板的参考平面离走线很远，3W 只是起点，敏感线还应缩短平行段并加地。 | [42] |
| 10 | 去耦电容只要"靠近"芯片就行 | 关键在环路电感：电容到电源脚、电容到地的路径都要短，走线和过孔的电感会抵消电容的作用 [29][32]。TI 建议距离小于 0.5 cm，走线长宽比不超过 3:1，不要在电容和芯片之间打过孔 [32]。另见 3.3 节的分歧。 | [29][32] |
| 11 | 把模拟地和数字地分开总是更好 | **【分歧】** ADI MT-031 建议"拿不准时，先分割，之后再用跳线连接" [28]。TI SLYT512 引用 Ott 的观点，认为"总是优先只用一个地平面，再分区布局" [30]。ADI 2022 年的 Analog Dialogue 认为，单个 ADC、数字电流小的情况下，"单一完整地平面是最好的方法" [31]。**对小型 MCU 板：用单一地平面，元件按功能分区摆放。** | [28][30][31] |

---

## 3. 技术清单

### 3.1 线宽与电流

**IPC-2152 与 IPC-2221 的区别** [35]
- IPC-2221 的内层曲线来自从板上取下、在空气中通电的导线。IPC-2152 增加了板内测试和真空测试，覆盖 1、2、3 oz 铜，测试电流约到 20 A。
- IPC-2152 公布的温度数据来自不带铜平面的聚酰亚胺测试板。附近有铜平面时，同样温升下可以承载更大电流，但功耗也更大。
- 两个标准都偏保守。Altium 访谈的专家认为旧图表"过于保守"，IPC-2152"仍然很保守"。

**IPC-2221 曲线拟合公式** [37]：I = k · ΔT^0.44 · A^0.725。外层 k = 0.048，内层 k = 0.024；A 为截面积（mil²），ΔT 为温升（°C）。线宽 = A / (铜厚 oz × 1.378 mil)。

**外层 1 oz 铜、按上式计算的线宽【推导】**

| 电流 | ΔT = 10 °C | ΔT = 20 °C |
|---|---|---|
| 0.5 A | 4.5 mil（0.12 mm） | 3.0 mil（0.08 mm） |
| 1 A | 11.8 mil（0.30 mm） | 7.8 mil（0.20 mm） |
| 2 A | 30.8 mil（0.78 mm） | 20.2 mil（0.51 mm） |
| 3 A | 53.8 mil（1.37 mm） | 35.3 mil（0.90 mm） |
| 5 A | 108.9 mil（2.77 mm） | 71.5 mil（1.82 mm） |

- 交叉验证：Altium 标注为"IPC-2152 示例表"的 1 oz、10 °C 数据是 1 A/10 mil、2 A/30 mil、3 A/50 mil、5 A/110 mil [36]，与上表基本一致。Sierra Circuits 的 IPC-2152 计算器示例（外层 1 oz、3 A、温升 20 °C、附近有铜平面）给出 35.1 mil [38]，与上表的 35.3 mil 吻合【推导】。**【未核实】** IPC-2152 原始图表需付费购买，本文没有直接核对。
- 经验值：10 mil 线宽适合绝大多数低电流模拟和数字信号；电流超过 0.3 A 的走线可能需要加宽 [17]。
- 实例：一个两层 1 oz 的 EasyEDA Pro 案例用了 0.25 mm 信号线和 2 mm 电源主干；作者同时提醒，这些线宽只适用于该板，不是通用的电流上限 [48]。
- 过孔载流：TI SLVA959B 的表 3-1（IPC-2152，温升 10 °C，1 oz）给出 8 mil 0.55 A、10 mil 0.81 A、12 mil 0.84 A、16 mil 1.1 A [32]。**【未核实】** 表头写的是"via diameter"，原文没说明指孔径还是外径。按孔径理解，0.3 mm（约 12 mil）孔约 0.8 A。大电流换层时应使用多个过孔 [13][32]。
- **EasyBoard 默认建议【推导】：** 信号线 0.25 mm，是嘉立创 1 oz 最小线宽 0.10 mm 的 2.5 倍。电源线按上表 10 °C 一列再留余量：0.5 A 以内取 0.3–0.4 mm，1 A 取 ≥0.5 mm，2 A 取 ≥1.0 mm，3 A 及以上取 ≥1.5 mm 或改用铺铜。

### 3.2 嘉立创两层板工艺参数（1 oz）

| 项目 | 嘉立创下限 | EasyBoard 建议默认值【推导】 | 来源 |
|---|---|---|---|
| 最小线宽 / 线距（1 oz） | 0.10 / 0.10 mm（4/4 mil） | 线距 ≥0.15 mm，信号线宽 0.25 mm | [39][40] |
| 最小线宽 / 线距（2 oz） | 0.16 / 0.16 mm | — | [39][40] |
| 线宽公差 | ±20%（0.1 mm 线实测 0.08–0.12 mm 算合格） | 不要按下限设计 | [40] |
| 过孔孔径 / 外径 | 0.15 / 0.25 mm（中文页标为"非常规"）；英文页另列极限值 0.1 / 0.2 mm，仅限板厚 ≤1 mm 且表面处理为沉金或 OSP | **0.3 / 0.6 mm**。孔径 ≥0.3 mm 为标准孔，不额外收费 [41] | [39][40][41] |
| 外径 − 孔径 | ≥0.1 mm，推荐 ≥0.15 mm | 0.3 mm | [39][40] |
| 过孔孔边到孔边 | 0.2 mm | ≥0.3 mm | [39][40] |
| 过孔孔到走线 | 0.2 mm | ≥0.25 mm | [39] |
| 焊盘到走线 | ≥0.1 mm（原文："尽量大于此参数"） | ≥0.15 mm | [39][40] |
| 插件孔焊环（两层，1 oz） | 推荐 ≥0.25 mm，极限 0.18 mm | ≥0.25 mm | [39][40] |
| 走线或焊盘到板边 | 锣边 ≥0.2 mm，V 割 ≥0.4 mm | ≥0.5 mm | [39][40] |
| 外层铜厚 | 1 oz 起，可选 2 oz 等 | 1 oz | [40] |

**【分歧】** 嘉立创的中英文页面口径不同。中文页把 0.15/0.25 mm 过孔标为"非常规"，推荐最小孔径 ≥0.2 mm [40]；英文页把它列为常规最小值，另给出 0.1/0.2 mm 的极限值 [39]。检索摘要显示，嘉立创旧版帮助中心曾写两层板线宽 5 mil、最小过孔孔径 0.3 mm、外径 0.5 mm。**【未核实】** 原页面已经打不开。EEVblog 论坛成员也习惯以"JLC 5 mil 以上"作为参考 [7]。所以本文的默认值取保守值，下单前请以嘉立创当期页面为准。

### 3.3 电源与地

**地平面**
- 两层板尽量把底层整块作地，信号走顶层 [21][45]。ADI 指出，双面板理想情况下一面全部作地；实际做不到时至少保留 75%，并检查孤立的地"孤岛"和大块地之间的"细颈" [28]。
- 同一个接口的两个接地焊盘可共用回路。贴边焊盘没有放孔空间时，程序只在该连接器内部找已有地孔的地焊盘，核对短线、接孔引线的载流量和孔槽间距；电源预算未填写就保留待处理项。复核时沿实际铜线和电镀孔追到地平面。
- **细间距芯片反复报同一组地脚未连时**，先查 `routing_plan.json` 的 `groundVias.skipped`，对照实际焊盘和线路。用 `build --target modify --relayout --no-route` 可在独立候选上只做重排；该操作会清除原布线。空板也放不下时，量焊盘宽度、邻脚距离、起线方向及过孔占用。若邻近同一主地已有过孔，可在信号布线前用短线接到该孔或其同网焊盘，并核对回流和载流。晶振局部地等有专用汇入点的回路按原设计单独处理。将预布铜和过孔纳入信号布线障碍；布完及铺铜后分别读回断线、间距，再从下单铜层确认实际连接。
- 查看 `routing_plan.json` 的 `groundVias.skipped`。对每个未打孔的 VSS，沿该焊盘的实际铜追到参考地。地孔连接线按整段铜宽检查异网焊盘和封装槽孔；密脚处需要调整出线方向或利用同网裸露焊盘时，复查本脚到平面的真实连接和原生 DRC。
- 不要留未连接的地铜 [13]。顶层地铜通过过孔连到底层地，地过孔放在元件引脚旁 [13][21][23]。
- 不要把地当普通信号来布线。如果两层都必须走线，用栅格地：先放网格再布其它线，网格可以挪到另一层但不能删 [21]。栅格地不如完整地平面 [21]，Altium 认为它只适合低速或直流板 [23]。

**去耦电容**
- 10–100 µF 电解电容放在芯片 2 英寸以内；0.01–0.1 µF 电容尽量靠近电源脚；所有去耦电容都经过孔或短线接到大面积低阻抗地平面 [29]。
- TI 的要求：距离小于 0.5 cm，容值小的电容最靠近芯片，走线长宽比不超过 3:1，电容和器件之间不要打过孔，电流先进电容再进器件 [32]。
- 电容和芯片放在同一面，可以省掉过孔电感 [34]。乐鑫要求去耦电容靠近电源管脚，接地端靠近地孔 [45]。
- **【分歧】** 地如何连接有两种主张：
  - Electronics StackExchange 高票答主 Olin Lathrop 主张，MCU 的电源脚、地脚和去耦电容先在顶层连成局部网络，再只用一个点接主地平面，避免高频电流流过地平面、使其变成"中心馈电的贴片天线" [33][44]。
  - ADI 主张每个去耦电容都用短过孔直接接到低阻抗地平面 [28][29]。
  - EasyBoard 默认采用 ADI 和 TI 的做法（每个去耦电容就近打地过孔），因为它更容易自动检查【推导】。

**星形接地适用的场合**
- 星形接地的出发点：数字和模拟回流共用一段地阻抗时会互相干扰，所以让它们分别回到参考点。但高频回流很多时，单点接地很难做到低阻抗，实际仍要靠大面积地平面 [28]。
- 适合分割地加单点或桥接的场合：高精度混合信号，例如用 ≥20 位 Δ-Σ ADC 的称重系统 [30]；有多个混合信号器件、数字电流大的复杂系统 [31]。如果地是分割的，跨分割的走线只能从桥接处通过 [30]。
- 不要用磁珠跨接分割地 [23]。
- 对小型 MCU 板：单一地平面，元件按功能分区布局 [30][31]。

**大电流和开关环路**
- 需要手工布线，使环路面积最小 [47]。换层时用多个过孔 [13]。

### 3.4 信号完整性要点（小型 MCU 板）

- **回流连续性：** 约 MHz 以上，回流集中在信号线正下方；几十 kHz 时仍有一部分回流走直流路径 [26]。不要让信号跨越地缝或地平面空洞 [24][27]。跨越会导致辐射增加、传播延迟变大、干扰相邻信号、抖动增大和幅度下降 [27]。确实无法避免时，在跨越点附近放不大于 1 µF 的缝合电容 [27]。信号换层时，在换层过孔周围 200 mil（约 5 mm）以内对称地放地缝合过孔，越近越好 [27]。乐鑫要求 USB 每次换层都加一对地孔 [45]。
- **串扰与 3W 规则：** 见第 2 节第 9 条 [42]。平行走线时串扰最大，应限制平行长度 [42]。
- **过孔与残桩（stub）：** TI 要求过孔残桩小于 15 mil，这是多 Gbps 接口的要求 [27]，MCU 板通常不需要考虑。临界长度可以作参考：全速 USB 上升沿约 4 ns，临界长度约 2.4–6 in；高速 USB 上升沿 500 ps，临界长度约 0.3–0.75 in [46]。【推导】上升沿在纳秒级的 MCU 信号，几厘米以内的走线和分支可以按集总电路处理。
- **晶振：**
  - ST AN2867 §5.1：晶振尽量靠近 MCU，走线要短；用接地保护环包围；高频信号远离晶振；晶振下方铺专用地，并连接到最近的 MCU 地脚 [43]。
  - 乐鑫：晶振走线用地包围并布置密集地孔；时钟线不打孔换层；晶振下方不走任何信号；负载电容靠近晶振，接地焊盘靠近晶振的地焊盘 [45]。
  - **【分歧】** ST 认为保护环"必不可少" [43]；Olin Lathrop 认为把局部地单点接主地就够了，不必刻意用地线把晶振绕一圈 [44]。
  - **注意：** 乐鑫 ESP32-H2 要求晶振离芯片至少 1.8 mm [45]，而 ST 要求尽量靠近 [43]。不同芯片要求不同，以芯片手册为准。
- **USB 差分对（简要）：**
  - 差分阻抗 90 Ω [46]。TI 规定范围 81–99 Ω，对内偏斜不超过 50 mil [27]；乐鑫要求 ±10%，两线平行等长，下方有连续的参考地，尽量少换层 [45]。
  - 全速 USB（12 Mbps）对阻抗控制的要求宽松得多 [46]。
  - 两层板做 90 Ω 需要较宽的线或共面地。Altium 的例子是共面差分：线宽 9.5 mil、线间距 5 mil、到地 5 mil，具体数值取决于叠层 [46]。
  - 差分对尽量不弯折，必须弯折时夹角大于 135° [27]。
  - **【分歧】** TI 对内偏斜要求 ≤50 mil [27]；Altium 指出高速 USB 的总偏斜预算是 100 ps，约 0.6 in，并且包含线缆和对端电路板；文中举的 Arduino Uno 例子有约 180 mil 偏差，仍能工作 [46]。

#### 板厂叠层与当前编辑器的层厚

从 `getStackup()` 逐层核对铜箔和介质，特别是高速信号到第一个地面的介质厚度。指定的板厂叠层和编辑器层数相同，两份层厚仍可能不同。在最终 `release.md` 查订板目标和工程实值。嘉立创的[读取接口](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_layer.getstackup.html)从 4.1.93 开始支持；[覆写当前物理叠层接口](https://prodocs.lceda.cn/cn/api/reference/pro-api.pcb_layer.overwritecurrentphysicalstackingconfiguration.html)标注从 4.2 开始支持。遇到差异时明确列出，制造包随附叠层及板厂阻抗要求，工程没有成功回读前保留此差异。

#### 处理密脚芯片旁反复布不出的短网

按原厂应用图核对 PLL 滤波电容、偏置电阻等外围对应的芯片引脚。需要在器件面走短线时，将该段明确写为 `netProps.<网>.topOnly: true`。让无源件的信号端朝它服务的焊盘，地端有自己的回流空间。用上一轮真实封装在离线计划中比较改动，查看 `direct.tracks` 和 `direct.left`。一段短网受邻脚遮挡时，程序按完整线宽和间距在顶层找横、竖及 45° 路径；过长的局部绕行保留为待布。最后回读焊盘到外围的实际长度、层号、过孔和地端连接。芯片手册有更短上限时按手册核对。

#### 晶振局部地的制造图复核

独立回流有两项可分别验证的条件。先在最终制造铜层追踪晶振地、负载电容地与目标 VSS 焊盘之间的连续性。再在只读几何副本里切断指定汇合点，以同一块局部地和一处已知主地为探测点重查连通。切断后两点应分离；仍能连通就追查另一条路径，例如护环过孔直接碰到其他内层主地、顶层重铺或去耦支路提前并入地面。精确切口取自最终焊盘边界或约定接入截面，覆盖铜宽，保留相邻铜。以所有铜层和实际镀孔组成的网络复核，先只切设计指定的汇合点，保留其余铜面和过孔。两层各有一个颈部时，分别切开其中一层并查实际旁路。同时切掉多处可以定位旁路，单点验收仍以指定汇合点的切口为准。虚切只在分析副本上进行。记录源板、叠层、探测点、切口坐标、切断前后结果以及每个穿层点。测试未覆盖的层、钻孔或连通性写成待核。

嘉立创 2、4、6、8 层通孔板可用 [return_path.py](../scripts/return_path.py) 读取去重下单 ZIP。分析环境安装 gerbonara 1.6.3、Shapely 2.x；运行 `python return_path.py 板.zip --local G1 x y --vss GTL x y --main G2 x y --cut GTL xmin ymin xmax ymax`，把坐标换成本版 Gerber 的毫米坐标。三个探测点分别取局部地、目标焊盘和已确认的公共地实铜。切口使用焊盘内的实际汇合位置与边界；旋转焊盘需确认矩形切口不会误删旁路。检查输出中的两个布尔值并保留输入坐标。该脚本读取 GTL、连续编号的内层及 GBL，核对铜层数与订单相符，适用于电镀通孔/槽和可选非电镀通孔，不验证振荡裕量；不同叠层或钻孔格式须用相应 CAM 工具分析。

在与制造文件同版的 PCB 上，用 `pcb_pads.js` 的 `signalIntegrity=true` 回读实际走线和孔。按封装外形、负载电容及 OSC 铜线圈出保护多边形，对每个受限信号层运行 [zone_routes.py](../scripts/zone_routes.py)。例如 `python zone_routes.py readback.json --layer 2 --point 10 10 --point 14 10 --point 14 13 --point 10 13 --allow GND`。示例只测编辑器层 ID 2（底层）。省略 `--layer` 可扫描全部启用铜层，先核对位号及敏感信号覆盖区，再逐层收窄允许网络。四层的物理 L1/L2/L3/L4 对应编辑器 ID 1/15/16/2。局部改线或改禁铺后，比较各层新增和减少的实际铜。用同一坐标把顶、底层保留的信号线叠到各自相邻的参考面上，查走线是否跨过新缺口及其回流路径。示例坐标须换成当前板的毫米坐标。脚本用铜线半宽、过孔外径找出碰到区域的线段及通孔，输出网络与坐标。回读缺少弧线的几何时，单列待 CAM 复查的网络。焊盘、覆铜、保护地连续性及晶振起振要分别验证。

### 3.5 自动布线前后检查清单

**布线前**
1. 先布局：先固定连接器位置，再按功能分组摆放元件，尽量减少飞线交叉 [19]。去耦电容靠近对应引脚 [47]。
2. 设网络类和规则：电源、地、差分、模拟、普通信号分别设线宽和间距。规则不要卡在板厂下限上 [39][47]。
3. 先规划并保护关键网络：MCU 的电源、地、去耦电容和晶振 [33]；差分对按实际叠层成对规划并保护 [18]；开关电源和大电流回路 [47][48]。

**布线后**
4. DRC 零错误，再跑嘉立创 DFM 检查。DRC 只检查启用的规则，不等于可制造 [48]。
5. 检查底层地的完整性：剩余面积目标 ≥75%，没有孤岛和细颈 [28]。移动元件后重新生成铺铜 [48]，删除未连接的地铜 [13]。
6. 检查回流：时钟、USB 等信号下方有没有被底层走线切出的地缝 [24][27]；换层处附近有没有地过孔 [27][45]。
7. 检查过孔：统计每个网络的过孔数，过孔扎堆通常说明布局有问题 [47]。
8. 检查线宽：电源线按电流和温升核算，而不是只满足最小值 [17][47]。
9. 检查去耦环路：电容到引脚小于 5 mm，电容和芯片之间没有过孔 [32]。
10. 检查晶振：走线短、下方没有信号穿过、有地包围 [43][45]。
11. 检查 USB：线宽和间距一致，两线等长，没有多余的弯折和换层 [27][45][46]。
12. 清理锐角，尤其是焊盘出线和 T 形接点处 [9][49]；清理不必要的绕行和长线 [49]。
13. 检查大电源轨：自动布线器通常画不好，需要手工加宽或改用铺铜 [49]。
14. 检查热焊盘：小封装无源件、插件引脚连接大面积铜时要加热焊盘；IC 一般不需要，大块电源铺铜按情况决定 [52]。
15. 复查丝印：后加的过孔可能压在丝印文字上 [47]。
16. 检查过孔压焊盘：任何过孔的孔环都不要落在贴片焊盘上（焊接时吸锡、虚焊）。嘉立创 EDA 专业版 4.1.126 实测：**同网络**过孔打在贴片焊盘里，编辑器 DRC 不报（异网络会报），所以 DRC 为 0 不代表没有，以 EasyBoard 的过孔核对为准。散热焊盘里有意打的散热过孔除外，下单时选塞孔或盖油（DFM-03）。

---

## 4. 来源分歧与未能核实之处汇总

1. **直角带来的阻抗变化幅度：** 中文业界流传的"7%–20%"[14] 与 TDR 实测（125 ps 测不出 [3]；20 ps、20.5 mil 线约 5 Ω [2]）矛盾，本文以实测为准。
2. **酸阱：** 大多数论坛和工程来源认为 90° 不是问题 [6][7][9]，但锐角仍需清理 [9][10][11]。Altium"碱性蚀刻所以没有酸阱"的理由 [12] 不严谨。Cadence 2022 年文章的"直角外角被蚀窄"只看到检索摘要，正文未能读取。
3. **45° 是否更可靠：** Elliot & Brown 的试验中，45° 弯折反而更容易在弯折处失效 [5]，与"45° 更可靠"的说法相反。这只是一项研究，审稿意见也指出高温区测温偏粗【未核实，来自检索摘要】。
4. **Brooks 1998 年的 EMI 测试：** 只看到 Altium 的转述 [3]，原文 PDF 打不开。
5. **去耦电容接地方式：** 局部地网单点接主地 [33][44]，与每个电容就近过孔接地平面 [28][29]，两种主张并存。
6. **模拟地和数字地分割：** ADI MT-031 [28]，与 TI SLYT512 / Ott [30]、ADI 2022 [31] 观点不同。
7. **晶振保护环：** ST 认为必不可少 [43]，Olin Lathrop 认为不必要 [44]。
8. **USB 偏斜：** TI 要求 ≤50 mil [27]，Altium 认为实际容差大得多 [46]。
9. **嘉立创工艺参数：** 中英文页面口径不同 [39][40]，旧版帮助中心的数值【未核实】。
10. **IPC-2152 原始图表需付费购买，没有直接核对。** 线宽表由 IPC-2221 公式计算 [37]，并与 Altium [36]、Sierra [38] 的数据交叉对照。
11. **栅格地 7 dB 的结论：** All About Circuits 引用了 Ott《Electromagnetic Compatibility Engineering》10.5.3 节，但没有明确说明这是 Ott 本人的研究 [22]。
12. **Electronics StackExchange 上的直角讨论：** 没有找到专门讨论直角走线的高票帖。SE 相关结论取自酸阱 [9][10]、去耦 [33]、晶振 [44] 和自动布线 [19] 几个问题。
13. **中文论坛：** 电子发烧友和 21ic 上没有检索到合适的原帖。B 站转载的 EDA365 文章被验证码拦截，未能读取。中文来源用的是嘉立创 [40][51]、北大讲义 [20]、乐鑫指南 [45]，以及 NextPCB 的中文业界分析 [14]。

---

## 5. 来源列表

1. Howard Johnson, "Who's Afraid of the Big Bad Bend?", *EDN*, 2000-05. https://www.sigcon.com/Pubs/edn/bigbadbend.htm
2. Eric Bogatin, "Should You Worry About 90 Degree Bends in Circuit Board Traces?", *Signal Integrity Journal*, 2021-04-13. https://www.signalintegrityjournal.com/articles/2104-should-worry-about-90-degree-bends-in-circuit-board-traces
3. Altium Resources（Kella Knack；含 Peterson 仿真、Brooks 1998 转述）, "Slaying the PCB 90° Right-Angle Bend Dragon". https://resources.altium.com/p/slaying-900-right-angle-bend-dragon
4. Altium Resources（Zachariah Peterson）, "PCB Routing Angle Myths: 45-Degree Angle Versus 90-Degree Angle". https://resources.altium.com/p/pcb-routing-angle-myths-45-degree-angle-versus-90-degree-angle
5. J. Elliot, J. Brown, "An Investigation into the Failure Characteristics of External PCB Traces with Different Angle Bends", *Journal of Electronic Testing* 39(1):103–110, 2023, DOI 10.1007/s10836-023-06043-0（摘要经 Crossref 核实）. https://link.springer.com/article/10.1007/s10836-023-06043-0
6. Hackaday, "What's the Deal with Square Traces on PCBs", 2019-06-26. https://hackaday.com/2019/06/26/whats-the-deal-with-square-traces-on-pcbs
7. EEVblog Forum, "Acid traps" 讨论帖. https://www.eevblog.com/forum/eda/acid-traps-310805/
8. EEVblog Forum, "right angel traces" 讨论帖, 2013. https://www.eevblog.com/forum/beginners/right-angel-traces/?all
9. Electronics StackExchange, "Are acid traps real? (2014)". https://electronics.stackexchange.com/questions/115653/are-acid-traps-real-2014
10. Electronics StackExchange, "What is an acid trap". https://electronics.stackexchange.com/questions/445614/what-is-an-acid-trap
11. Siemens PCB Flow Blog, "4 less obvious PCB DFM violations", 2020-03-16. https://blogs.sw.siemens.com/pcbflow/2020/03/16/4-less-obvious-pcb-dfm-violations/
12. Altium Resources, "7 Common Misconceptions about PCB Design". https://resources.altium.com/p/7-common-misconceptions-about-pcb-design
13. Sierra Circuits (ProtoExpress) KB, "PCB Design Layout". https://www.protoexpress.com/kb/pcb-design-layout/
14. NextPCB, "The Influence and Calculation of the PCB Trace (Right Angle)"（中文业界流传分析的英文版）. https://www.nextpcb.com/blog/the-influence-and-calculation-of-the-pcb-trace
15. Altium Resources, "Any Angle Routing: When Should You Use It?". https://resources.altium.com/p/any-angle-routing-when-should-you-use-it
16. Numerical Innovations 支持论坛, Gerber 中的圆弧输出. https://numericalinnovations.freshdesk.com/support/discussions/topics/14000015454
17. Altium Resources, "Top 5 PCB Design Layout Guidelines You Need to Know". https://resources.altium.com/p/top-pcb-design-guidelines-every-pcb-designer-needs-to-know
18. Altium Documentation, "Automated Board Layout using the Situs Topological Autorouter". https://www.altium.com/documentation/altium-designer/pcb/routing/situs-topological-autorouter
19. Electronics StackExchange, "Autoroute or not?"（JRE、Neil_UK 的回答：曼哈顿布线 + 栅格地）. https://electronics.stackexchange.com/questions/487398/autoroute-or-not
20. 北京大学电子学实验室, 《PCB 制版说明》. https://eelab.pku.edu.cn/docs/20181113143235057656.pdf
21. Microchip, AVR040 *EMC Design Considerations* §4.7.5 "Two-layer Boards". https://onlinedocs.microchip.com/oxy/GUID-52972CAB-8C1D-44E1-99A1-4899C2769960-en-US-2/GUID-FCA6F4C8-473A-497F-A0AE-42F4DEE9B54F.html
22. All About Circuits, "Multipoint Grounding: Gridded Ground for Double-Sided PCBs"（引 Ott《EMC Engineering》§10.5.3）. https://www.allaboutcircuits.com/technical-articles/multipoint-grounding-gridded-ground-for-double-sided-pcbs/
23. Altium Resources, "Understanding 2-Layer PCB Ground Planes". https://resources.altium.com/p/understanding-ground-planes-your-two-layer-pcb
24. Altium Resources, "Never Cross a Ground Plane Gap in High Speed PCB Design". https://resources.altium.com/p/never-cross-a-ground-plane-gap-in-high-speed-pcb-design
25. Altium Resources, "Pros and Cons of Orthogonal Trace Routing in Multilayer PCBs". https://resources.altium.com/p/the-case-against-orthogonal-trace-routing-in-multilayer-pcbs
26. Altium Resources, "What is the Electrical Return Path in a PCB?". https://resources.altium.com/p/what-return-current-path-pcb
27. Texas Instruments, SPRAAR7J *High-Speed Interface Layout Guidelines*, 2023-02. https://www.ti.com/lit/pdf/spraar7
28. Analog Devices, MT-031 *Grounding Data Converters and Solving the Mystery of "AGND" and "DGND"*. https://www.analog.com/media/en/training-seminars/tutorials/MT-031.pdf
29. Analog Devices, MT-101 *Decoupling Techniques*. https://www.analog.com/media/en/training-seminars/tutorials/MT-101.pdf
30. Texas Instruments, SLYT512 *Grounding in mixed-signal systems demystified, Part 2*（Sanjay Pithadia；引 Ott, "Partitioning and Layout of a Mixed-Signal PCB", 2001）. https://www.ti.com/lit/pdf/SLYT512
31. Analog Devices, *Analog Dialogue*, "What Are the Basic Guidelines for Layout Design of Mixed-Signal PCBs?"（Chesser & Porley, 2022-09）. https://www.analog.com/en/resources/analog-dialogue/articles/what-are-the-basic-guidelines-for-layout-design-of-mixed-signal-pcbs.html
32. Texas Instruments, SLVA959B 应用笔记：§5.3 旁路电容 https://www.ti.com/document-viewer/lit/html/SLVA959B/GUID-493E926A-2ED6-4F34-B6D0-898A36A271F9 ；表 3-1 过孔载流 https://www.ti.com/document-viewer/lit/html/SLVA959B/GUID-F81CF4B0-A8D1-4CFC-A514-446480F98089
33. Electronics StackExchange, "Decoupling caps, PCB layout"（Olin Lathrop 的回答）. https://electronics.stackexchange.com/questions/15135/decoupling-caps-pcb-layout
34. Altium Resources, "Decoupling Capacitor Connections: Traces or Vias?". https://resources.altium.com/p/decoupling-capacitor-connections-traces-or-vias
35. Altium Resources, "IPC-2221 vs. 2152: The Truth About PCB Trace Current Ratings". https://resources.altium.com/p/ipc-2221-vs-2152-truth-about-pcb-trace-current-ratings
36. Altium Resources, "PCB Trace Width vs. Current Table for High Power Designs". https://resources.altium.com/p/pcb-trace-width-vs-current-table-high-voltage-design
37. Qorvo, PCB Trace Power Handling Calculator（IPC-2221 曲线拟合常数）. https://www.qorvo.com/design-hub/design-tools/interactive/pcb-trace-power-handling-calculator
38. Sierra Circuits, Current Carrying Capacity Calculator (IPC-2152). https://www.protoexpress.com/resources/current-carrying-capacity-calculator/
39. JLCPCB, PCB Manufacturing & Assembly Capabilities. https://jlcpcb.com/capabilities/pcb-capabilities
40. 嘉立创, PCB 工艺参数. https://www.jlc.com/portal/vtechnology.html
41. JLCPCB Help, "In what cases will there be charged extra"（2026-11-10 更新）. https://jlcpcb.com/help/article/in-what-cases-will-there-be-charged-extra
42. Altium Resources, "Crosstalk Analysis, Reduction, and Elimination Techniques in PCB Design". https://resources.altium.com/p/crosstalk-elimination-techniques-in-altium-designer
43. STMicroelectronics, AN2867 *Oscillator design guide for STM8S, STM8A and STM32 microcontrollers*, Rev 10 (2015-08) §5.1，本文据镜像核实. 镜像：https://www.raltron.com/webproducts/technical/technical_notes/Oscillator-design-guide-for-STM8S-STM8A-and-STM32-microcontrollers-ST-MICRO-1.pdf ；官方最新版：https://www.st.com/resource/en/application_note/an2867-oscillator-design-guide-for-stm8afals-and-stm32-microcontrollers-stmicroelectronics.pdf
44. Electronics StackExchange, "Competing PCB Crystal layout recommendations"（Olin Lathrop 的回答）. https://electronics.stackexchange.com/questions/39136/competing-pcb-crystal-layout-recommendations
45. 乐鑫, ESP32-H2 硬件设计指南 · PCB 布局设计（中文）. https://docs.espressif.com/projects/esp-hardware-design-guidelines/zh_CN/latest/esp32h2/pcb-layout-design.html
46. Altium Resources, "Routing Requirements for a USB Interface on a 2-Layer PCB". https://resources.altium.com/p/routing-requirements-usb-20-2-layer-pcb
47. JLCPCB Blog, "Can PCB Autorouters Really Deliver Production-Ready Designs?". https://jlcpcb.com/blog/pcb-autorouter-production
48. JLCPCB Blog, "GPT-6 Astra PCB Design in EasyEDA Pro: What Worked, What Failed, and What We Learned"（2026-09-15，2026-11-10 更新）. https://jlcpcb.com/blog/gpt-6-astra-pcb-design-in-easyeda-pro
49. Altium Resources, "Best PCB Routing Practices after Auto Routing Goes the Distance". https://resources.altium.com/p/best-pcb-routing-practices-after-auto-routing-goes-distance
50. EEVblog #93, "PCB Autorouters Suck", 2010-06-12. https://www.eevblog.com/2010/06/12/eevblog-93-pcb-autorouters-suck/
51. 嘉立创EDA专业版帮助文档, "布线拐角". https://prodocs.lceda.cn/cn/pcb/route-routing-corner/index.html
52. Altium Resources, "Thermal Relief Guidelines for PCB Layout". https://resources.altium.com/p/how-to-design-circuit-boards-with-thermal-relief-pads
53. Hackaday, "Stuck Designing Two-Layer PCBs? Give Four Layers a Try", 2019-03-27（两层板 50 Ω 线宽约 110 mil）. https://hackaday.com/2019/03/27/stuck-designing-two-layer-pcbs-give-four-layers-a-try
54. Ucamco, Gerber Layer Format Specification（"Circular Interpolation (G02/G03)" 章节，本文只核对了目录）. https://www.ucamco.com/en/gerber
55. Altium Documentation, "Layer Directions"（外层通常设为横向和竖向；"Any" 方向一般只用于单面板）. https://www.altium.com/documentation/cstu/layer-directions

### USB 接口的实物走线

按完整器件型号确定速率和端点。四层、六层的受支持叠层可在同一信号层为同序平行的两列焊盘生成偏移或绕障的对线。成对的线以相同的转向绕开障碍，折点按实际铜宽线距展开。不同方向的焊盘列、换层、分支和经过串联器件的通道仍要单独处理。报错给出阻挡焊盘时，从同版 PCB 读回坐标，检查扇出朝向、器件位置、可用走廊和参考面。请保留需求中的每一对，逐段从接口量到芯片，分别核对 USB-C 两个插向。板子有三个端口时，只量一对不能代表另两对；导通及 DRC 通过也不能证明高速眼图。

细脚距 QFN 先用实物焊盘核算出线。若叠层给出的铜宽一开始就碰相邻焊盘，两端移动串阻也无法解决。四层 1.6 mm 可比较 7628 和 3313。3313 的 L1–L2、L4–L3 都用 0.0994 mm 介质，与已估算的六层 3313 外层截面相同；可试 6.7 mil 宽、12 mil 边距，完整回读间距、参考面和换层。下单选择对应叠层，请板厂确认阻抗。四层 3313 当前是同截面计算和几何验证，尚无样板阻抗实测。[板厂叠层表](https://jlcpcb.com/impedance)
