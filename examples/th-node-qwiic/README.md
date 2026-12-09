# th-node-qwiic：34 × 26 mm USB-C 温湿度节点（双 I²C + Qwiic）

## 2026-12-09 重新布线

DeepSeek Harness 在 `Board1_4` 上加长 45° 倒角并优先选用斜向焊盘出线。本轮 PCB DRC 0，固定线段完整保留 49/49。低于线宽的横竖转向倒角由 5 处降为 2 处。可编辑工程、原理图、布线图和下单文件见下方链接。

USB-C 只取电的两层采集板：STM32F103C8T6 读板载 AHT20，另一条**独立 I²C** 接 3.3 V
Qwiic 扩展口；板载总线还挂一颗 24C02 EEPROM 存设备编号与校准参数。
SWD 下载口与 3.3 V UART 保留，UART 可直接接 Demo 1 的 CH340 串口板，也可两块板互连。

- 板框 **34 × 26 mm**（884 mm²），两层板，1.6 mm 厚，嘉立创常规工艺
- 30 个器件、16 种料；初版闭环 29/29 步通过，PCB DRC **0 错误**

## 总线与地址

| 总线 | 外设 | 说明 |
| --- | --- | --- |
| I²C1（板载） | AHT20 @ 0x38、24C02 @ 0x50 | 4.7 kΩ 上拉到 3V3（R3/R4） |
| I²C2（扩展） | Qwiic 口 J2 | 4.7 kΩ 上拉到 3V3（R8/R9），50 mA 预算 |
| USART1 | TXD/RXD ↔ Demo 1 或另一块同型板 | 3.3 V 电平 |
| SWD | SWDIO / SWCLK / NRST | 5 针排针 |

**同地址为什么也能分别访问**：AHT20 只挂在 I²C1 上，Qwiic 口只挂在 I²C2 上，两条总线物理分开。
外接一颗 AHT20（同为 0x38）时，固件用 I2C1 句柄读板载、I2C2 句柄读外部，互不干扰；
若把外部传感器并到 I²C1 才会冲突。

## 引脚分配表（STM32F103C8T6，LQFP-48）

| 功能 | 信号 | MCU 引脚 | 板上连接 |
| --- | --- | --- | --- |
| I²C1 时钟 | SCL1 | PB6（42） | AHT20.3、24C02.6、R3 4.7 kΩ→3V3 |
| I²C1 数据 | SDA1 | PB7（43） | AHT20.4、24C02.5、R4 4.7 kΩ→3V3 |
| I²C2 时钟 | SCL2 | PB10（21） | J2.4、R8 4.7 kΩ→3V3 |
| I²C2 数据 | SDA2 | PB11（22） | J2.3、R9 4.7 kΩ→3V3 |
| USART1 发送 | TXD | PA9（30） | H2.3 |
| USART1 接收 | RXD | PA10（31） | H2.4 |
| SWD 数据 | SWDIO | PA13（34） | H1.2 |
| SWD 时钟 | SWCLK | PA14（37） | H1.3 |
| 复位 | NRST | 7 | H1.4、R2 10 kΩ↑、C11 100 nF↓ |
| 启动 | BOOT0 | 44 | 直接接 GND（只从 Flash 启动） |
| 状态灯 | LED | PB12（25） | R7 1 kΩ → LED1 → GND |

## 连接器引脚

| 连接器 | 位号 | 脚 1 | 脚 2 | 脚 3 | 脚 4 | 脚 5 |
| --- | --- | --- | --- | --- | --- | --- |
| SWD（2.54 mm 1×5） | H1 | 3V3 | SWDIO | SWCLK | NRST | GND |
| UART（2.54 mm 1×4） | H2 | 3V3 | GND | TXD | RXD | — |
| Qwiic（1.0 mm 1×4） | J2 | GND（黑） | 3V3（红） | SDA2（蓝） | SCL2（黄） | — |
| USB-C 16P | J1 | VBUS→5V | CC1/CC2 各 5.1 kΩ→GND | — | — | 数据脚不接 |

EEPROM 地址：A0/A1/A2 接地 → **0x50**；WP 接地（允许写入）。
设备编号和校准参数由固件写入。写入时按所用 EEPROM 数据手册的页写限制分段。

## 电源预算（扩展口按 50 mA 核算）

| 负载 | 电流 |
| --- | --- |
| STM32F103C8T6（预算） | 40 mA |
| AHT20 | 1 mA |
| 24C02（写入时） | 3 mA |
| 状态灯 | 1.3 mA |
| **Qwiic 扩展口** | **50 mA** |
| 合计（最坏） | **95.3 mA** |

3V3 由 XC6206P332MR（200 mA）从 USB 5 V 稳压，**设计上限 120 mA**（额定 60 %），
最坏负载 95.3 mA 占额定 48 %，余量约 25 mA；ngspice 直流工作点算出 LDO 输出 95.6 mA、
功耗 0.162 W。本次设计中没有为稳压器单独铺散热铜。5 V 输入网络按 150 mA 设计。

## 器件（BOM，16 种 / 30 个）

| 位号 | 型号 | 封装 | 立创编号 | 库 | 说明 |
| --- | --- | --- | --- | --- | --- |
| U1 | STM32F103C8T6 | LQFP-48 | C8734 | 扩展 | 主控，内部 HSI，无晶振 |
| U2 | XC6206P332MR-G | SOT-23-3 | C5446 | 基础 | 5 V → 3.3 V，200 mA |
| U3 | AHT20 | DFN 3×3 | C2757850 | 扩展 | 温湿度，I²C1 @0x38 |
| U4 | 24C02 | SOP-8 | C2984961 | 扩展 | 编号/校准参数，I²C1 @0x50 |
| J1 | TYPE-C-31-M-12 | SMD 16P | C165948 | 扩展 | USB-C，仅供电 |
| J2 | SM04B-SRSS-TB | 1.0 mm 1×4 | C160404 | 扩展 | Qwiic 扩展口 |
| H1 | PZ254V-11-05P | 2.54 1×5 | C492404 | 扩展 | SWD |
| H2 | PZ254V-11-04P | 2.54 1×4 | C2691448 | 扩展 | UART |
| C1–C4, C6, C7, C11–C13 | 100 nF | 0402 | C1525 | 基础 | VDD×3、VDDA、VBAT、AHT20、NRST、EEPROM、Qwiic |
| C5, C8, C9 | 1 µF | 0402 | C52923 | 基础 | VDDA、LDO 输入 / 输出 |
| C10 | 10 µF | 0805 | C15850 | 基础 | 3V3 储能 |
| R2 | 10 kΩ | 0402 | C25744 | 基础 | NRST 上拉 |
| R3, R4, R8, R9 | 4.7 kΩ | 0402 | C25900 | 基础 | 两路 I²C 上拉 |
| R5, R6 | 5.1 kΩ | 0402 | C25905 | 基础 | USB-C CC 下拉 |
| R7 | 1 kΩ | 0402 | C11702 | 基础 | LED 限流 |
| LED1 | KT-0603R | 0603 | C2286 | 基础 | 红色状态灯 |

## 板框与布局

- 34 × 26 mm，两层板；USB-C 在左板边，Qwiic 在右板边，SWD / UART 在下板边。
- AHT20 放在**右上角**，距稳压器约 23 mm、距 MCU 约 13 mm，中间隔地平面；装外壳时在它附近留通风口。
- 电源 15 mil、信号 8 mil，直连 22/50 由固定脚本完成；过孔 101 个（地 31 + 缝合 27 + 信号 43），无过孔压焊盘。

## 验证记录（`runs/20261207-084937-th-node-qwiic/`）

| 项目 | 结果 |
| --- | --- |
| 初版设计闭环 | 29/29 步通过 |
| 规格检查 | 0 错误、0 建议、1 提示 |
| 原理图网表 | 104/104 连接一致，多连 0，料号不符 0 |
| 符号 vs 手册 | U1 48/48、U2 3/3（AHT20 手册是图片，人工核对） |
| 电源仿真 | 17 项通过（3V3 3.300 V、5V 4.990 V、LDO 95.6 mA / 0.162 W） |
| 器件降额 | 21/21 通过（C11 因网络电压未知跳过） |
| PCB 排布规则 | 12/12 通过 |
| PCB DRC | 0 错误 |
| 发版核对 | Gerber 11 个、BOM 16 行 / 30 个器件、坐标 30 个、17 个网络一致 |

## 串口接法

**接 Demo 1 的 CH340 串口板**（3.3 V 电平，排针 1=5V、2=3V3、3=GND、4=TXD、5=RXD、6=DTR、7=RTS）：

| 本板 H2 | CH340 板 |
| --- | --- |
| 2 GND | 3 GND |
| 3 TXD | 5 RXD |
| 4 RXD | 4 TXD |
| 1 3V3 | 不接 |

**两块同型板互连**（各自 USB 供电，只共地）：

| A 板 H2 | B 板 H2 |
| --- | --- |
| 2 GND | 2 GND |
| 3 TXD | 4 RXD |
| 4 RXD | 3 TXD |
| 1 3V3 | 不接（两块板的 3V3 不要并联） |

## 已知事项

1. **丝印位号隐藏 14 个**（H2、C1、C4、C5、C6、C8、C10、C12、C13、R2、R5、R6、R7、R8）：
   板子密，放不下；装配以坐标文件 `Board1_4_CPL.utf8.csv` 为准。
2. **BOOT0 直接接地**：只从 Flash 启动，用 SWD 下载；不能再用串口 ISP。
   如需保留串口 ISP，改版时应为 BOOT0 设计可选择的启动电平。
3. **AHT20 手册引脚表是图片**，程序无法自动核对；按奥松手册与 LCSC 符号接线
   （1=NC、2=VDD、3=SCL、4=SDA、5=GND、6=NC），已人工核对。
4. **7 种扩展库料**（U1、U3、U4、J1、J2、H1、H2）的装配费用以下单页面为准。J1 的通孔固定脚、H1 和 H2 按插件处理。
5. **USB 只供电**：D+/D− 未接，固件不能用 USB 通信；UART 用 PA9/PA10。
6. AHT20 与 24C02 都在 I²C1，总线电容按 2 个器件 + 排针估算，100 kHz 下 4.7 kΩ 上拉足够；
   若再往 I²C1 并器件，注意总电容与上拉取值。
7. 初版两块板（Board1、Board1_2）是布线失败的历史版本，交付板为 **Board1_4**。

## 复现与改板

在 EasyBoard 仓库根目录运行以下命令，从交付规格新建一个独立工程。

```sh
easyboard lint examples/th-node-qwiic/spec.json --parts examples/th-node-qwiic/parts.json
easyboard build examples/th-node-qwiic/spec.json --project th-node-qwiic-repro --target new-project --decide agent
```

使用嘉立创 EDA 专业版打开本次更新的可编辑工程，交付板为 `Board1_4`。原理图、布线图及制造文件均来自该板的闭环记录。

[可编辑工程](eda-project/th-node-qwiic.eprj3) · [下单文件](release/) · [PCB 布线图](images/pcb_routed.png)

- [P1 · MCU 与 AHT20](images/schematic-1.png)
- [P2 · Qwiic 与 EEPROM](images/schematic-2.png)
- [P3 · USB-C 与 SWD / UART](images/schematic-3.png)
