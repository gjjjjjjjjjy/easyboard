# 立创官方板卡工程目录

收录 2026-12-09 时立创开发板官方账号公开的 58 个项目（8 页）。工程名链接到发布页，可打开原理图、PCB 与作者发布的附件。协议列记录发布页的标注，使用原工程文件时按对应项目的许可和说明。 [立创开发板官方账号](https://oshwhub.com/li-chuang-kai-fa-ban) · [立创开发板技术文档中心](https://wiki.lckfb.com/zh-hans/)

按需求找功能块，优先打开同型号、同修订的图纸。想查层数、参考面、BGA 扇出、等长或电源平面，读 [多层板案例](lckfb-multilayer-cases.md)。想移植最小系统、USB 串口、I²C 或隔离接口，读 [参考电路](lckfb-reference-designs.md)。表格的「查」项指明应从该工程核实的内容。

## 处理器、FPGA 与高速接口

| 官方项目 | 电路与 PCB 查阅重点 | 发布页协议 |
| --- | --- | --- |
| [立创·泰山派4M（RK3588）开发板](https://oshwhub.com/li-chuang-kai-fa-ban/project_milnigbx) | RK3588、LPDDR5、HDMI 输入和输出、DP/eDP、MIPI、USB 与 PCIe。先看多层案例。12 层，第三方报道 | CC BY-NC-SA 4.0 |
| [立创·泰山派3M（RK3576）开发板](https://oshwhub.com/li-chuang-kai-fa-ban/project_gzzvrwqn) | RK3576、RK806S-5、LPDDR5、eMMC、以太网及多路显示和 CSI。先看多层案例。10 层，官方规格 | CC BY-NC-SA 4.0 |
| [立创·泰山派 RK3566 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-tai-shan-pai-kai-fa-ban) | RK3566 卡片电脑。查 LPDDR4、存储、高速连接及板间扩展。8 层，拆板与工程记录 | GPL 3.0 |
| [立创·泰山派 RK3566-1F 金手指核心板](https://oshwhub.com/li-chuang-kai-fa-ban/tai-shan-pai-1f-jin-shou-zhi-he-xin-ban) | RK3566、存储和金手指 SoM。查核心板侧电源、地、复用与高速引脚 | CC BY-NC-SA 4.0 |
| [泰山派 RK3566-1F 金手指全功能底板](https://oshwhub.com/li-chuang-kai-fa-ban/tai-shan-pai-1f-jin-shou-zhi-quan-gong-neng-di-ban) | V0.0.2 底板采用 12 V 输入。查金手指针序、USB、显示、摄像头与网络接口 | CC BY-NC-SA 4.0 |
| [泰山派 RK3566-1F 金手指快速验证板](https://oshwhub.com/li-chuang-kai-fa-ban/tai-shan-pai-1f-jin-shou-zhi-kuai-su-yan-zheng-ban) | V1.0.1 快速验证底板。先查供电、调试串口及基本启动条件 | CC BY-SA 4.0 |
| [立创·逻辑派 FPGA-G1 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-luo-ji-pai-g1-kai-fa-ban) | 高云 GW2A、GD32F303、DDR3、HDMI。用扇出、叠层和训练流程核对。6 层，官方课程 | GPL 3.0 |
| [立创·庐山派 K230 CanMV 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-lu-shan-pai-k230-canmv-kai-fa-ban) | K230、外置 LPDDR4、三路 CSI、DSI 与电源入口保护。先看多层案例。6 层，官方对比表 | GPL 3.0 |
| [立创·庐山派 Lite K230D CanMV 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/project_igyymfwv) | K230D 集成内存、摄像头及显示端口。查与 K230 标准版的接口差异。6 层，官方对比表 | CC BY-NC-SA 4.0 |
| [立创·逻辑派 FPGA-Z1 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-luo-ji-pai-z1-kai-fa-ban) | PGC4KD、JTAG 与扩展 IO。查各 Bank 电压、启动和连接器 | GPL 3.0 |
| [立创·衡山派 D133EBS 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-heng-shan-pai-d133ebs-kai-fa-ban) | D133EBS、RGB 与 LVDS。查面板供电、背光及信号映射 | OpenAtom OHL 1.0 |
| [泰山派底部 4G / Hub2.0 / ET100 HS 扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/tai-shan-pai-di-bu-4g_hub2-0_et100_hs-kuo-zhan-ban) | 39 针 FPC 引出 USB 2.0 Hub、mini PCIe 形态 4G 模块和百兆网口。核对连接器承载的实际协议 | GPL 3.0 |
| [立创·3.1 英寸 MIPI 屏幕扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-3-1-cun-mipi-ping-mu-kuo-zhan-ban) | 庐山派与泰山派的 MIPI 屏幕转接。核对两端 FPC、背光与触控供电 | GPL 3.0 |
| [pix-esp32-p4](https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb) | ESP32-P4、USB 与泰山派 10.1 英寸 MIPI 屏。核对 DSI 通道、屏供电与背光 | MIT License |
| [胖妞手机泰山派 RK3566 扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/tai-shan-pai-pang-niu-shou-ji-kuo-zhan-ban) | 泰山派手持设备扩展。查显示、触控及扩展板连接，按对应工程核对层数 | GPL 3.0 |

## 无线与低功耗

| 官方项目 | 电路与 PCB 查阅重点 | 发布页协议 |
| --- | --- | --- |
| [立创·BK7258模组](https://oshwhub.com/li-chuang-kai-fa-ban/project_gwvxztxf) | Wi-Fi 6、音视频、显示接口。按模组文件核对天线边界及外设复用 | CC BY-NC-SA 4.0 |
| [立创·实战派 ESP32-S31 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/project_wxwsirbz) | ESP32-S31、GC0308、触摸屏、ES8389、IMU、SD 与 PMU。查唤醒和负载开关 | CC BY-NC-SA 4.0 |
| [立创·Candis ESP32-S31 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/project_spaoolal) | ESP32-S31、AMOLED 触控、音频、TG28-ESP。查屏供电和 PMU 使能 | CC BY-NC-SA 4.0 |
| [立创·实战派 ESP32-C3 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/xd-esp32c3-aiot-v1_3_2) | ESP32-C3、原生 USB 与无线。查启动状态、目标电源和射频布局 | GPL 3.0 |
| [立创·黄山派 SF32LB52 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-huang-shan-pai-sf32lb52-kai-fa-ban-v1-2) | SF32LB52、低功耗蓝牙、屏和音频。查电池域、休眠和唤醒电路 | GPL 3.0 |
| [立创·实战派 ESP32-S3 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-shi-zhan-pai-esp32-s3-kai-fa-ban) | 单个 USB 口经 Hub 提供原生 USB 和串口，另有摄像、触摸和音频 | GPL 3.0 |
| [立创·ESP32S3R8N8 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-esp32s3r8n8-kai-fa-ban) | ESP32-S3、存储与 USB。查具体订货型号和被 PSRAM 占用的 IO | GPL 3.0 |
| [立创蓝牙模组插件版小智 AI 机器人](https://oshwhub.com/li-chuang-kai-fa-ban/ji-yu-li-chuang-kai-yuan-lan-ya-mo-zu-de-xiao-zhi-ai-dui-hua-ji-qi-ren) | 插件蓝牙模组、音频及外部扩展。查主板与模组的信号电平和供电方向 | CC BY-NC-SA 4.0 |

## MCU、最小系统与控制器

| 官方项目 | 电路与 PCB 查阅重点 | 发布页协议 |
| --- | --- | --- |
| [立创·天猛星 MSPM0G3507 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-tian-meng-xing-mspm0g3507-kai-fa-ban) | MSPM0G3507 电赛板。查入口保护、下载和板上扩展 | CC BY-NC-SA 4.0 |
| [立创·天巧星 MSPM0G3519 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/project_ajdvhsaj) | MSPM0G3519 核心板、IO 底板、无线串口、XDS110。查板间供电与调试边界 | CC BY-NC-SA 4.0 |
| [立创·梁山派天空星开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-liang-shan-pai-tian-kong-xing-kai-fa-ban) | LQFP100 兼容核心板。分别查每个 MCU 变体的供电脚、调试脚和复用 | GPL 3.0 |
| [立创·地奇星 RA6E2 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/di-qi-xing-ra6e20-kai-fa-ban) | RA6E2 最小系统与扩展接口。查复位、调试、ADC 参考与引脚复用 | GPL 3.0 |
| [立创·地文星 CW32F030C8T6 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-di-wen-xing-cw32f030c8t6-kai-fa-ban) | CW32F030C8T6 核心板。查 ADC 参考、调试与底板边界 | GPL 3.0 |
| [立创·地阔星 STM32F103C8T6 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/lichuang-gekuo-star-stm32f103c8t6-development-board) | STM32F103C8T6、SWD、USB-C 供电和扩展口。查数字、模拟、备份电源及启动 | GPL 3.0 |
| [立创·ColorEasyPico2 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-coloreasypico2-kai-fa-ban) | RP2350A、USB 下载、Flash 和 GPIO。查启动脚、外部存储和复用 | GPL 3.0 |
| [立创·天机星 TMS320F28P550 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-tian-ji-xing-tms320f28p550-kai-fa-ban) | TMS320F28P550 与控制外设。查 PWM、采样与调试接口分配 | CC BY-NC-SA 4.0 |
| [立创·地正星 MSPM0L1306 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-di-zheng-xing-mspm0l1306-kai-fa-ban) | MSPM0L1306 电赛核心板。查低功耗供电、下载和扩展 | GPL 3.0 |
| [立创·地猛星 MSPM0G3507 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-di-meng-xing-mspm0g3507-kai-fa-ban) | 紧凑 MSPM0G3507 核心板。查供电、调试和底板引出 | GPL 3.0 |
| [立创·ColorEasyDuino 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-coloreasyduino-kai-fa-ban) | Arduino 形态基础板。查连接器针序、供电和下载方式 | GPL 3.0 |
| [立创·GD32E230 开发板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-gd32e230-zui-xiao-xi-tong-ban) | GD32E230、CH340N。查 UART 下载、启动和电源去耦 | GPL 3.0 |
| [立创·梁山派开发板](https://oshwhub.com/li-chuang-kai-fa-ban/liang-shan) | GD32F450ZGT6 核心板及系列变体。查各版 MCU 和底板资源 | GPL 3.0 |

## 下载、测量与电源

| 官方项目 | 电路与 PCB 查阅重点 | 发布页协议 |
| --- | --- | --- |
| [立创·DAPLINK 仿真下载器](https://oshwhub.com/li-chuang-kai-fa-ban/DAPLink) | STM32F103CBT6、USB 与目标板调试口。查目标参考电平和针序 | CC BY-NC-SA 4.0 |
| [XDS110 下载器](https://oshwhub.com/li-chuang-kai-fa-ban/xds110-xia-zai-qi) | TI 下载和仿真电路。查 USB 设备端、目标供电及调试接口 | CC BY-NC-SA 4.0 |
| [立创 DAPLINK 调试工具](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-daplink-diao-shi-gong-ju) | 在线／脱机下载、串口、5 V／3.3 V／PD。查各供电口、测量路径和对外供电边界 | GPL 3.0 |
| [立创串口工具 CH340X](https://oshwhub.com/li-chuang-kai-fa-ban/lckfb-ch340x-usb-to-ttl-type-c) | 查 Type-C 入口、CC、USB 保护、3.3 V UART 和目标板供电路径 | GPL 3.0 |
| [立创串口工具 CH343P](https://oshwhub.com/li-chuang-kai-fa-ban/lckfb-ch343p-usb-to-ttl-type-a) | 查 UART 电平选择、限流和目标端供电 | GPL 3.0 |
| [立创串口工具 FT232](https://oshwhub.com/li-chuang-kai-fa-ban/lckfb-ft232-usb-to-ttl-type-a) | FT232RNL。查 VCCIO 选择、RTS/CTS、TNOW 和外供电 | GPL 3.0 |
| [立创·地奇星 RA6E2 数字电压电流表扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-di-qi-xing-ra6e2-dian-ya-dian-liu-biao-kuo-zhan-ban) | RA6E2 核心板与测量底板。查 ADC 输入范围、分压、采样回路和校准 | CC BY-NC-SA 4.0 |
| [立创·梁山派盖革计数器扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/he-fu-she-jian-ce-yi) | 盖革管计数和检测信号接口。核对管型、输入隔离及脉冲整形条件 | CC BY-SA 4.0 |
| [立创·地文星 CW32 数字电压电流表扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/cw32-shu-zi-dian-ya-dian-liu-biao-kai-fa-ban-tao-jian) | CW32 采样与显示。查电压分压、电流取样及标定 | GPL 3.0 |
| [5 V 充放一体电池模块](https://oshwhub.com/li-chuang-kai-fa-ban/5v-chong-fang-yi-ti-dian-chi-mo-kuai) | 电池充电与 5 V 输出。查充电电流、升压、保护和边充边放能力 | GPL 3.0 |

## 外设扩展、机器人与电机

| 官方项目 | 电路与 PCB 查阅重点 | 发布页协议 |
| --- | --- | --- |
| [天空星·筑基学习板](https://oshwhub.com/li-chuang-kai-fa-ban/tian-kong-xing-zhu-ji-xue-xi-ban) | AHT20-F、EEPROM、I²C 缓冲、隔离 RS-485/CAN、驱动与采样。先看参考电路 | CC BY-NC 4.0 |
| [微型双足机器人 EasyDuck](https://oshwhub.com/li-chuang-kai-fa-ban/project_xyaqiktm) | 泰山派 RK3566、舵机与机械装配。查舵机供电、控制总线及 ID 分配 | Apache 2.0 |
| [2021 电赛 F 题智能送药小车](https://oshwhub.com/li-chuang-kai-fa-ban/21-dian-sai-f-ti-zhi-neng-song-yao-xiao-che) | 小车控制板、供电和执行器接口。按功能拆分电机、传感及控制路径 | Public Domain |
| [天空星 2.0 英寸屏幕扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/tian-kong-xing-2-0-cun-ping-mu-kuo-zhan-ban) | 查屏幕 FPC、背光、安装及天空星核心板针序 | CC BY-NC-SA 4.0 |
| [立创·梁山派环境检测扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/huan-jing-jian-ce-kuo-zhan-ban) | 手持环境采集。查传感电源、总线和显示扩展 | GPL 3.0 |
| [立创·梁山派窗帘控制扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/chuang-lian-kong-zhi-kuo-zhan-ban) | 窗帘执行器与环境采集。查电机供电、方向控制及反馈接口 | GPL 3.0 |
| [电赛用 TI MSPM0 简易 PID 入门项目](https://oshwhub.com/li-chuang-kai-fa-ban/pid-jian-yi-ru-men-tao-jian) | MSPM0G3507、BDR6126D、编码器电机和 SPI 显示。查电机电源和反馈电平 | CC BY-NC-SA 3.0 |
| [立创·梁山派游戏机扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/tian-kui-xing-kuo-zhan-ban) | 游戏机人机界面。查显示连接、按键矩阵或独立输入及音频接口 | GPL 3.0 |
| [立创·梁山派交通灯扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/tian-gang-xing-kuo-zhan-ban) | 74HC595 串转并与 LED。查限流、上电初态及并行输出电流 | GPL 3.0 |
| [智能小车扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/zhi-nen-xiao-che-kuo-zhan-ban) | 小车扩展。查电机驱动、传感器和母线电源 | GPL 3.0 |
| [RGB_800X480 转接板](https://oshwhub.com/li-chuang-kai-fa-ban/rgb_mcu_480x800_transfer) | 梁山派 4.3 英寸 RGB 屏转接。查两端 FPC、背光和固定方式 | GPL 3.0 |
| [RGB_MCU_480X800 扩展板](https://oshwhub.com/li-chuang-kai-fa-ban/rgb_mcu_480x800) | 梁山派 RGB／MCU 屏幕扩展。按所用模式核对并行控制和数据脚 | GPL 3.0 |
