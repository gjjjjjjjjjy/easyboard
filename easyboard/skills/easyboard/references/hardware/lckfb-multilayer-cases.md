# 立创官方多层板设计案例

按接口和 PCB 难点找同类板，再用新板实际的器件、叠层和装配工艺定规格。下表的层数是单块 PCB 的铜层数。逐层铜用途与制造截面分别看工程叠层和板厂生产资料。 [完整工程目录](lckfb-project-catalog.md) · [多层板设计与核对](multilayer.md)

| 铜层 | 板卡 | 适合查什么 | 层数依据 |
| --- | --- | --- | --- |
| 4 | CH32V208 简易万用表 | 模拟采样、BLE 天线、电源和地的分工 | 补充案例，见 [嘉立创 EDA 官方课程](https://wiki.lceda.cn/zh-hans/course-projects/microcontroller/ch32-multimeter/sch-pcb-design.html) |
| 6 | 逻辑派 FPGA-G1 V1.0 | BGA 扇出、DDR3 分组等长、HDMI | [官方工程与课程](https://openkits-wiki.easyeda.com/zh-hans/fpga-ljpi/open-source-hardware/index.html) · [六层 Layout 课程](https://www.bilibili.com/list/ml1327485395?bvid=BV1gyNgeHEWN&oid=113966034456384) |
| 6 | 庐山派 K230 CanMV | 外置 LPDDR4、MIPI CSI/DSI、三路电源入口 | [官方型号对比表](https://openkits-wiki.easyeda.com/storage/html/k230-vs-k230d/index.html) · [原理图](https://wiki.lckfb.com/zh-hans/lushan-pi-k230/open-source-hardware/diagram.html) |
| 6 | 庐山派 Lite K230D CanMV | SiP 内存、三路 CSI、显示、接口裁剪 | [官方型号对比表](https://openkits-wiki.easyeda.com/storage/html/k230-vs-k230d/index.html) · [原工程](https://oshwhub.com/li-chuang-kai-fa-ban/project_igyymfwv) |
| 8 | 泰山派 1M RK3566 | 盘中孔、分层扇出、参考地和多电源区 | 第三方核对原 PCB 工程及实板 [工程与拆板](https://www.eefocus.com/article/1831942.html) · [官方原工程](https://wiki.lckfb.com/zh-hans/tspi-rk3566/open-source-hardware/) |
| 10 | 泰山派 3M RK3576 | LPDDR5、eMMC、PMIC、多路高速接口 | [官方规格书第 1 页](https://datasheet.lcsc.com/datasheet/pdf/ff9f128eae94141e0091f6d65d06dd73.pdf?productCode=C54110287#page=1) · [官方原理图与 PCB](https://wiki.lckfb.com/zh-hans/tspi-3-rk3576/open-source-hardware/) |
| 12 | 泰山派 4M RK3588 | LPDDR5、PCIe、HDMI 输入与输出、USB 和摄像头 | 第三方发布报道，制造叠层待原工程核对 [发布报道](https://post.smzdm.com/p/a95kdp8p/) · [官方原理图与 PCB](https://wiki.lckfb.com/zh-hans/tspi-4-rk3588/open-source-hardware/) |

## 四层 CH32V208 简易万用表

- 课程的两个内层分别承担 GND／AGND 铜面和 3.3 V 电源。先按测量端子、保护与分压／分流器、放大器、ADC 放采样链路，再放显示、电源和 BLE 区。沿分流器两端追到采样放大器，确认采样取点避开承载被测电流的共用铜段。 [原理图与 PCB 设计](https://wiki.lceda.cn/zh-hans/course-projects/microcontroller/ch32-multimeter/sch-pcb-design.html) · [电路原理](https://wiki.lceda.cn/zh-hans/course-projects/microcontroller/ch32-multimeter/circuit-principle-analysis.html)
- 原板以 0 Ω 连接模拟地和数字地。新板按 ADC 数据手册和各功能区的返回电流布置地。采用同类分区时，沿实际走线核对参考铜区，重点看铜分割与 ADC 参考／采样回路的连接。 [原理图与 PCB 设计](https://wiki.lceda.cn/zh-hans/course-projects/microcontroller/ch32-multimeter/sch-pcb-design.html)
- BLE 馈线按 50 Ω 单端设计。从天线厂商资料取得匹配、参考面和净空，逐层检查天线区的铜及外壳影响。按新板实际制造截面计算线宽。 [课程走线说明](https://wiki.lceda.cn/zh-hans/course-projects/microcontroller/ch32-multimeter/sch-pcb-design.html) · [嘉立创四层板 Layout 指南](https://wiki.lceda.cn/zh-hans/design-production/pcb-design/four-layer-board-layout.html)

## 六层逻辑派 FPGA-G1

- 确定 BGA、DDR3、HDMI 和 DC/DC 的位置后，先数最拥挤的 BGA 焊盘行需要多少出线通道，再确定孔型、信号层和参考面。课程第 10–16 讲展示叠层、阻抗规则、BGA 与 DDR 扇出及去耦布局。查看 V1.0 工程的实际层表和回流铜用于比对。 [官方工程](https://openkits-wiki.easyeda.com/zh-hans/fpga-ljpi/open-source-hardware/index.html) · [Layout 课程](https://www.bilibili.com/list/ml1327485395?bvid=BV1gyNgeHEWN&oid=113966034456384)
- 第 21–26 讲按数据、地址及 HDMI 组织走线，第 40–41 讲调 DDR3 数据时序。新板逐字节列 DQ、DM 和 DQS±，按控制器要求以组内 DQS 为基准核对偏斜，再独立设置 CK±、地址、命令与控制线的时序约束。记录每组的信号层、参考面和过孔，计算时采用该 FPGA 封装的延时数据。 [Layout 课程](https://www.bilibili.com/list/ml1327485395?bvid=BV1gyNgeHEWN&oid=113966034456384)
- HDMI 按每对实际源、目的和连接器地脚布路径，再核对各对参考地、差分过孔和长度。DDR3 在目标速率及温度、电压边界检查训练与读写。 [G1 硬件资料与引脚分配](https://openkits-wiki.easyeda.com/zh-hans/fpga-ljpi/open-source-hardware/index.html)

## 六层庐山派 K230 与 Lite K230D

- 标准版有外置 LPDDR4，官方原理图 §2.9 在 SoC 端标注芯片内部走线长度。把封装与 PCB 传播延时合进对应数据组和时钟组，按原厂时序口径核对。Lite 使用 128 MB SiP 内存，取其自身的供电脚、启动与连接器。两版共有六层和三路 2-lane CSI。 [K230 原理图 §2.9–2.12](https://wiki.lckfb.com/zh-hans/lushan-pi-k230/open-source-hardware/diagram.html) · [官方参数对比](https://openkits-wiki.easyeda.com/storage/html/k230-vs-k230d/index.html)
- 标准版的 CSI0 与 CSI1 可在外部组合成一组 4-lane，原板也做了两路之间的等长。需求包含组合时纳入跨端口时序预算。每个实际使用的端口都要列 FPC 朝向、lane／时钟、极性、地脚、传感器 I²C、复位和供电。 [原理图 §2.11 CSI](https://wiki.lckfb.com/zh-hans/lushan-pi-k230/open-source-hardware/diagram.html)
- Type-C、排针 5 V、宽压入口分开列各自的保护、稳压和返回电流路径。共存的入口要核对倒灌。电源成立后再用实际摄像头、显示面板和转接板验证。 [原理图与保护电路](https://wiki.lckfb.com/zh-hans/lushan-pi-k230/open-source-hardware/diagram.html) · [官方型号对比](https://openkits-wiki.easyeda.com/storage/html/k230-vs-k230d/index.html)

## 八层泰山派 1M RK3566

- 拆板文章按原设计文件列出 L1 顶层信号、L2 地、L3 信号、L4 电源、L5 地、L6 信号、L7 电源、L8 底层信号，并展示 RK3566 焊盘处的盘中孔。该记录对应文章拆解的主板，介质、盲孔起止层和钻孔构造以对应修订的制造资料为准。 [第三方拆板与原工程观察](https://www.eefocus.com/article/1831942.html) · [官方硬件入口](https://wiki.lckfb.com/zh-hans/tspi-rk3566/open-source-hardware/)
- 逐层定位 BGA 逃线、去耦供电和高速线的返回路径。L3、L6、L8 的参考面按实际铜区与相邻介质判定，检查线下方的电源分区和地。目标板采用盘中孔时，按封装间距与板厂能力核对孔径、填孔盖铜及钻孔文件。 [拆板与铜层记录](https://www.eefocus.com/article/1831942.html) · [多层板回流与发版](multilayer.md)

## 十层泰山派 3M RK3576

- 官方规格书确认主板为十层。可根据官方 2026-02-09 批次 BOM 的 U1 RK3576、U2 RK806S-5、U10 LPDDR5、U14 eMMC 查原图。先以 PMIC 建完整电源树，标各电源域、上电条件和回路，再按选择的存储器核对供电与 DDR 初始化配置。 [官方规格书](https://datasheet.lcsc.com/datasheet/pdf/ff9f128eae94141e0091f6d65d06dd73.pdf?productCode=C54110287#page=1) · [官方 BOM](https://wiki.lckfb.com/zh-hans/tspi-3-rk3576/cost-explanation/bom-20260209.html) · [LPDDR 选型](https://wiki.lckfb.com/zh-hans/tspi-series/lpddr-selection.html)
- 先规划内存扇出与电源去耦，再给 HDMI、USB、MIPI、以太网和 PCIe 分配各自通道。参考原工程时逐层核对信号、铜面和板厂截面。 [官方原理图与 PCB](https://wiki.lckfb.com/zh-hans/tspi-3-rk3576/open-source-hardware/)

## 泰山派 4M RK3588

- 官方项目有 PCIe 3.0 原理图页，另有 HDMI 输入／输出、DP、eDP、MIPI、USB 和千兆以太网接口。按原图分清各接口 TX/RX、参考时钟、复位和控制信号，逐段核对 PCIe 通道的信号方向、AC 耦合电容归属和换层孔。 [官方设计图](https://oshwhub.com/li-chuang-kai-fa-ban/project_milnigbx) · [资料下载](https://wiki.lckfb.com/zh-hans/tspi-4-rk3588/download-center.html)
- 选内存时核对具体 SKU、SoC 支持清单、颗粒封装和初始化文件。用本案做制造规格时，从对应 PCB 及板厂资料取得实际层序、铜面用途、介质和阻抗数据。 [官方 LPDDR 选型](https://wiki.lckfb.com/zh-hans/tspi-series/lpddr-selection.html) · [第三方发布报道](https://post.smzdm.com/p/a95kdp8p/)

## 其他高速工程

| 场景 | 查阅对象和用途 |
| --- | --- |
| SoM 与底板 | 泰山派 1F 的金手指核心板、全功能底板 V0.0.2、快速验证板 V1.0.1，按各自工程查针序、供电与 PCB 层数。标每组高速信号和配对地脚，按插座及金手指的编号方向复核。 [1F 硬件](https://wiki.lckfb.com/zh-hans/tspi-1f-rk3566/open-source-hardware.html) |
| 主控到面板 | 衡山派 D133EBS 可查 RGB/LVDS，立创 3.1 英寸屏可查 MIPI DSI 转接，pix-esp32-p4 可查 USB 连接电脑与 MIPI 面板。先核对协议、面板偏压和 FPC 针序，再从 PCB 取层序与阻抗。 [衡山派](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-heng-shan-pai-d133ebs-kai-fa-ban) · [3.1 英寸屏](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-3-1-cun-mipi-ping-mu-kuo-zhan-ban) · [pix-esp32-p4](https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb) |
| 扩展板层数 | 胖妞手机课程提到四层设计并给出两层的打样选项。按对应扩展板的工程或制造文件确认层数，再决定显示、触控和供电的参考方式。 [胖妞手机硬件课程](https://openkits-wiki.easyeda.com/zh-hans/tspi-rk3566/project-case/fat-little-cell-phone/mobile-phone-integrated-project.html) |
| USB Hub 与无线 | 实战派 ESP32-S3 的 USB Hub 下行分别接 MCU 和串口芯片。查 D+/D−、ESD、VBUS 与天线净空。 [实战派电路图](https://wiki.lckfb.com/zh-hans/szpi-esp32s3/beginner/introduction.html#_1-2-电路介绍) |

移植到 EasyBoard 时，按 [多层板设计与核对](multilayer.md) 填写支持的 `board.layers`（2、4、6、8）与对应生产叠层。由器件手册定接口和延时限制，从板厂截面求各层线宽、线距，再从实际 PCB 复核路径、地面、换层与孔型。十层及以上与 HDI 案例供手工设计和评审参考。DDR、MIPI、PCIe 等接口按厂家方法单独评估和测量。
