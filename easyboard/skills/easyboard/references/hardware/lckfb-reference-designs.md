# 立创官方板卡与参考电路

按需求找一个能提供原理图依据的功能块。打开工程或硬件说明，记下板卡型号、修订号和原理图页，再用所选器件的原厂手册重新确定引脚、供电和参数。公开工程提供电路组织、PCB 和调试线索。新板的适用性靠自己的网表、工况计算和实测确认。 [立创开发板发布主页](https://oshwhub.com/li-chuang-kai-fa-ban) · [官方板卡专辑](https://oshwhub.com/album/lichuang-development-board1)

查其他型号、原始 PCB 和发布页协议见 [立创官方工程目录](lckfb-project-catalog.md)。按四层混合信号、六层 FPGA／视觉或高层 SoC 找设计依据，见 [立创多层板案例](lckfb-multilayer-cases.md)。

## 常用参考板卡

| 板卡 | 可参考的功能块 | 官方工程与图纸入口 |
| --- | --- | --- |
| 地阔星 STM32F103C8T6 | 核心板、SWD、扩展底板接口 | [开源工程](https://oshwhub.com/li-chuang-kai-fa-ban/lichuang-gekuo-star-stm32f103c8t6-development-board) · [资料页](https://wiki.lckfb.com/zh-hans/dkx-stm32f103c8t6/) |
| 天空星·筑基 STM32F407 | I²C 多外设、EEPROM 地址与写保护、隔离 RS-485/CAN、外设引脚复用 | [板卡和逐页原理图](https://wiki.lckfb.com/zh-hans/fdb/fdb.html) · [引脚与拨码表](https://wiki.lckfb.com/zh-hans/web-tool/fdb-pinout/introduce.html) |
| 实战派 ESP32-S3 | 单口 USB Hub、串口自动下载、USB 原生接口、音频与数字电源 | [开源工程](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-shi-zhan-pai-esp32-s3-kai-fa-ban) · [分块原理图](https://wiki.lckfb.com/zh-hans/szpi-esp32s3/beginner/introduction.html#_1-2-电路介绍) |
| CH340X Type-C 串口工具 | Type-C 设备端入口、3.3 V UART、USB 保护和状态指示 | [开源工程](https://oshwhub.com/li-chuang-kai-fa-ban/lckfb-ch340x-usb-to-ttl-type-c) · [原理图说明](https://wiki.lckfb.com/zh-hans/usb2ttl/ch340x/) |
| CH343P Type-A 串口工具 | 3.3 V/5 V 逻辑选择、外供电限流、硬件流控 | [原理图与开源地址](https://wiki.lckfb.com/zh-hans/usb2ttl/ch343p/) |
| FT232 Type-A 串口工具 | FT232RNL 的 VCCIO 切换、双路外供电和 TNOW 引出 | [开源工程](https://oshwhub.com/li-chuang-kai-fa-ban/lckfb-ft232-usb-to-ttl-type-a) · [原理图说明](https://wiki.lckfb.com/zh-hans/usb2ttl/ft232/) |

## STM32F103 最小系统与调试

- 先在原理图列全 VDD/VSS、VDDA/VSSA、VBAT、BOOT 和复位。使用无独立备份电池的 3.3 V 系统时，VBAT 接系统电源。F103C8T6 的 GPIO 映射按 LQFP48 核对，SWDIO 为 PA13、SWCLK 为 PA14。需要复位下连接时把 NRST 一起引出，调试器参考电平接目标板 3.3 V。 [地阔星开源工程](https://oshwhub.com/li-chuang-kai-fa-ban/lichuang-gekuo-star-stm32f103c8t6-development-board) · [STM32F103x8/xB 手册](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf)
- F103 的每路数字 VDD 配本地 100 nF，VDD3 旁另放 4.7 µF。VDDA 使用 1 µF 与 10 nF，并让电源和地的回路就近闭合。规格可把第一只电容的 `near` 指向电源焊盘，再把第二只电容指向第一只的电源焊盘。核对实际摆位和回流。 [ST 电源图 14](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=36)

## USB 串口与下载

- 按信号路径画 Type-C 设备端。CC1、CC2 各自接下拉，正反插的数据触点分别并成 D+、D−，从连接器经过低电容 ESD 器件到 USB 收发端。确认 ESD 回流、连接器信号地、5 V 到各电源轨的路径和 VBUS 插入充电量。用芯片手册核对精确型号。CH340X 的逻辑输入耐受和 CH340C 的 VCC/V3 接法各有条件。 [立创 CH340X 原理图](https://wiki.lckfb.com/zh-hans/usb2ttl/ch340x/) · [沁恒 CH340 手册入口](https://www.wch-ic.com/downloads/CH340DS1_PDF.html)
- 把逻辑电平和对外供电写成两个独立条件。FT232RNL 工程根据 E5V 选择 VCCIO，默认用板载 3.3 V。目标板 UART 走 TX→RX、RX→TX 和 GND。两板各自供电时只接这三根。外供电时按同一 USB 源合计两路外接负载和板载负载，按已配置状态与实际限流能力给出预算。 [立创 FT232 原理图说明](https://wiki.lckfb.com/zh-hans/usb2ttl/ft232/#_2-2-原理图说明)
- 需要一个 USB 口同时提供原生 USB 和串口时，实战派 ESP32-S3 用 Hub 的两个下行端口分别接 MCU USB 和转串口芯片。只要一个功能时选对应路径。把 EN、启动脚和 DTR/RTS 分配画成启动状态表，复核上电默认、正常复位、进入下载和串口软件同时改变两根握手线的结果。再按模组订货型号查 PSRAM 占脚和板边天线净空。 [实战派 ESP32-S3 分块原理图](https://wiki.lckfb.com/zh-hans/szpi-esp32s3/beginner/introduction.html#_1-2-电路介绍) · [乐鑫 ESP32-S3 原理图指南](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html)

## I²C 传感器与 EEPROM

- 参考筑基的原理图第 3.3.10 节，先列总线实例和 7 位地址。AHT20-F 的 0x38 与 AT24C02 的默认 0x50 可以共存。EEPROM 的 A0–A2 和 WP 要画出电平来源，需要地址可配时再接拨码。外接器件可能有相同固定地址时，分配独立总线或可独立选择的复用器通道。 [筑基 I²C 原理图](https://wiki.lckfb.com/zh-hans/fdb/fdb.html#_3-3-10-i2c-device) · [板卡地址与拨码表](https://wiki.lckfb.com/zh-hans/web-tool/fdb-pinout/introduce.html)
- 上拉按每一段的电压、器件灌电流与总线电容计算。筑基 V1.1 用 PCA9517 分隔板载与排针侧的电容负载。它会双向转发地址，同地址器件仍需分配到独立总线或可选通通道。移植时用 `easyboard calc i2c-pullup` 核对阻值；用示波器复核波形，尤其是叠加多个模块自带上拉之后。 [筑基设计修改记录](https://wiki.lckfb.com/zh-hans/fdb/fdb.html#_3-3-10-i2c-device) · [NXP I²C 规范](https://www.nxp.com/docs/en/user-guide/UM10204.pdf) · [PCA9517 手册](https://www.nxp.com/docs/en/data-sheet/PCA9517.pdf)
- 如果改用裸 AHT20 的 C2757850，按本料号参考图使用局部 RC。EasyBoard 的 `i2c-sensor` 模板给出 330 Ω 串联和 10 µF 本地滤波，并将其生成的上拉接到滤波后的电源。复核两线被拉低时的压降、高电平门限以及 VDD 与总线上电时序。 [奥松 AHT20 手册应用图](https://aosong.com/userfiles/files/media/AHT20%E6%B8%A9%E6%B9%BF%E5%BA%A6%E4%BC%A0%E6%84%9F%E5%99%A8%E8%AF%B4%E6%98%8E%E4%B9%A6%E4%B8%AD%E6%96%87%E7%89%88%20B5-202406.pdf#page=8)

## 隔离 RS-485

- 筑基的隔离端口把 MCU 侧控制信号、电源与总线侧分开。画图时从 MCU 的 UART 和方向控制走到隔离器，再到总线侧收发器、TVS、端接与端子。筑基的 SP485EEN 用总线侧隔离 5 V 供电，选其他收发器时按其手册重算。为逻辑与总线侧各自命名电源、地和回流。 [筑基隔离电源](https://wiki.lckfb.com/zh-hans/fdb/fdb.html#_3-3-3-isolated-power-supply) · [筑基 CAN / RS-485 原理图](https://wiki.lckfb.com/zh-hans/fdb/fdb.html#_3-3-5-can-rs485)
- EasyBoard 的 `circuit rs485` 是共地转接模板。隔离板要显式建两套电源和两张地网，分配发送、接收、方向三条隔离通道，并在实际每一铜层检查隔离带、覆铜和过孔。直流工作点仿真把地网用作同一个参考点，供电通过仅能作电源计算的旁证。
- 用选定收发器的手册确定 DE、RE、A/B 极性和空闲保障。把 120 Ω 终端放在总线端点，接口装在中间节点时可断开。用两端实际线缆核对空闲和收发方向切换。 [MaxLinear SP3485 手册](https://www.maxlinear.com/ds/sp3485.pdf?productId=513#page=7)

## 写进新规格

用一句电气行为描述每个需要复用的功能块，然后写出 `入口 → 保护 → 电源或信号路径 → 负载 → 回流`。把器件料号、供电电压、地址或跳线默认状态写进设计记录。实际网络用 `nets`，电源出入口和外接负载用 `netProps`，刻意不用的脚写 `noConnect`。检查时对照新板的器件手册与导出网表，保留采用的官方工程链接和具体图页。

## 模拟采样与编码器电机

- 地奇星数字电压电流表用 RA6E2 核心板和测量扩展板。把电压分压、分流器、电流放大和 ADC 量程分别展开，按实际取样网络和校准点核对。官方资料记录 V1.2 上 ADC 通道丝印有误，接线和固件通道名应由当前原理图和实板确认。 [地奇星原理图与校准](https://wiki.lckfb.com/zh-hans/a6e2/project/voltammeter.html) · [扩展板硬件设计](https://wiki.lckfb.com/zh-hans/ptp/project/dqx/dqx-circuit.html)
- TI MSPM0 PID 套件用 MSPM0G3507、BDR6126D、编码器电机和 SPI 显示。复制接口组织时先分开电机电流路径和编码器／MCU 电源，分别核对驱动保护条件、堵转电流、A/B 相电平与插座针序。PCB 布完沿电机供电回路核对压降、最窄铜段及对编码器信号的影响。 [立创 PID 硬件工程](https://oshwhub.com/li-chuang-kai-fa-ban/pid-jian-yi-ru-men-tao-jian) · [电机驱动设计](motor-drive.md)
