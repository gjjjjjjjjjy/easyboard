# aht20-node：USB-C 供电的 STM32F103 + AHT20 温湿度采集板

两层板，板框 **32 × 24 mm**，USB-C 5 V 进，3.3 V 给 MCU 与传感器；
SWD 下载口、状态灯、3.3 V UART 排针齐全，UART 可直接接 Demo 1 的 CH340 串口板。

## 接口

| 接口 | 位号 | 引脚 |
| --- | --- | --- |
| USB-C（仅供电，无数据线） | J1 | VBUS → 5V；CC1/CC2 各 5.1 kΩ 下拉 |
| SWD 下载 | H1（2.54 1×5，下板边） | 1=3V3、2=SWDIO(PA13)、3=SWCLK(PA14)、4=NRST、5=GND |
| 3.3 V UART | H2（2.54 1×4，下板边） | 1=3V3、2=GND、3=TXD(PA9)、4=RXD(PA10) |
| 状态灯 | LED1 | PB12 → 1 kΩ → LED → GND，高电平点亮 |

### 接 Demo 1 的 CH340 串口板

串口板排针是 1=5V、2=3V3、3=GND、4=TXD、5=RXD、6=DTR、7=RTS（3.3 V 电平）。接法：

| 本板 H2 | 串口板 |
| --- | --- |
| 2 GND | 3 GND |
| 3 TXD | 5 RXD |
| 4 RXD | 4 TXD |

两块板各用自己的 USB 口供电，GND 共地，TXD 与 RXD 交叉连接。3V3 电源脚保持断开。

## 主要器件

| 位号 | 型号 | 封装 | 立创编号 | 说明 |
| --- | --- | --- | --- | --- |
| U1 | STM32F103C8T6 | LQFP-48 | C8734 | 主控，内部 HSI，无外部晶振 |
| U2 | XC6206P332MR-G | SOT-23-3 | C5446 | 5 V → 3.3 V，200 mA |
| U3 | AHT20 | DFN 3×3 | C2757850 | I²C 温湿度，地址 0x38 |
| J1 | TYPE-C-31-M-12 | SMD 16P | C165948 | USB-C 母座 |
| H1 / H2 | PZ254V-11-05P / -04P | 2.54 | C492404 / C2691448 | SWD / UART |
| C1–C4, C6, C7, C11 | 100 nF | 0402 | C1525 | VDD×3、VDDA、VBAT、AHT20、NRST |
| C5, C8, C9 | 1 µF | 0402 | C52923 | VDDA、LDO 输入 / 输出 |
| C10 | 10 µF | 0805 | C15850 | 3V3 储能 |
| R1/R2 | 10 kΩ | 0402 | C25744 | BOOT0 下拉、NRST 上拉 |
| R3/R4 | 4.7 kΩ | 0402 | C25900 | I²C 上拉 |
| R5/R6 | 5.1 kΩ | 0402 | C25905 | USB-C CC 下拉 |
| R7 | 1 kΩ | 0402 | C11702 | LED 限流 |
| LED1 | KT-0603R | 0603 | C2286 | 状态灯 |

25 个器件、14 种料。发版结果为基础库 9 种、扩展库 5 种。H1、H2 的通孔脚和 J1 的通孔固定脚按手焊处理。

## 供电与时钟

- 5 V 从 USB-C 进来，1 µF 去耦后进 XC6206，输出 3.3 V（1 µF + 10 µF），按 **120 mA** 设计（LDO 额定 200 mA 的 60 %）。
  STM32F103C8 全速跑约 40 mA，AHT20 约 1 mA，余量够。
- **没有装晶振**：USB 只取电、不跑数据，UART/I²C 用内部 HSI 足够（115200 波特率常温误差可接受）。
  以后若要做 USB 数据或高精度波特率，需要补 8 MHz 晶振和负载电容。
- BOOT0 由 R1 10 kΩ 下拉到 GND（从 Flash 启动）；要串口 ISP 时需外部把 BOOT0 拉高。
- NRST 有 10 kΩ 上拉和 100 nF 到地，同时引到 SWD 排针。

## 传感器位置（通风、远离热源）

- U3 放在板子的**右上角**，距稳压器 U2 约 **22 mm**、距 MCU 约 **13 mm**，中间隔着地平面；
  附近只有 C7（去耦）这些不发热的小件，远离 USB 口与 LDO。
- 装外壳时在 AHT20 附近预留通风口，让环境空气流经传感器，避免灌封胶或泡棉堵住通气路径。
- 如需更极端的隔离，可在 U3 周围开槽或用细线把传感器引到板外，本板预留了改造空间。

## 板框与布线

- 板框 **32 × 24 mm** 两层板，1.6 mm 厚，JLC 常规工艺。
  比最初的自动排布（30.5 × 43 mm）**面积小 41%**，从竖版改成了横版。
- USB-C 贴左板边，SWD 与 UART 两个排针并排放下板边，AHT20 在右上角，LDO 在左下靠 USB 口。
- 信号 8 mil，电源 15 mil；整板地铜，地焊盘就近打孔，缝合过孔 32 个，无孤立地铜。

| 指标 | 结果 |
| --- | --- |
| 原理图网表 | 82/82 连接一致，多连 0 |
| 引脚名核对 | U1 手册 48/48，U2 3/3；AHT20 手册无可识别引脚表，已按立创符号核对 |
| 电源仿真 | 15 项全部通过 |
| 器件降额 | 12/12 通过，1 项跳过（缺应力参数） |
| PCB DRC | 0 错误 |
| 发版核对 | Gerber 11 个文件、BOM 14 行 / 25 器件、坐标 25 个、16 网络一致 |
| 板框 | 32 × 24 mm（768 mm²） |

## 已知事项

- 原理图 2 条 `CHECKFLOATPIN` 警告：AHT20 的 1、6 脚是 NC，悬空符合手册。
- USB-C 仅供电，展示版未配置 USB ESD 保护。
- 状态灯接 PB12（高电平点亮），不是 Blue Pill 的 PC13。
- LDO 是 200 mA 档，给外部 3.3 V 供电时请控制在 120 mA 以内。
- 尝试过 30 × 22 mm，曾在排布检查中报出 C1 与 R2 焊盘重叠。32 × 24 mm 是本次通过闭环及发版检查的版本。
- 展示版的 C7 是 100 nF，10 µF 的 C10 位于稳压端。奥松参考电路要求在 AHT20 电源与地之间放置 10 µF 去耦电容。打样前需复核传感器端去耦，采集性能待实测。[奥松 AHT20 手册典型应用电路](https://www.aosong.com/userfiles/files/media/Data%20Sheet%20AHT20.pdf#page=9)

## 复现

```sh
easyboard build examples/aht20-node/spec.json --decide agent
easyboard build examples/aht20-node/spec.json --decide agent --target modify --relayout
easyboard release --project aht20-node --board Board1 --spec examples/aht20-node/spec.json
```

展示使用 2026-12-07 的 32 × 24 mm 运行记录。复跑可验证流程，布局规则更新后自动放置的器件坐标可能变化。查看这次发版的原样布局请打开 [嘉立创 EDA 可编辑工程](eda-project/aht20-node.eprj3)。

- [下单文件](release/)
- [原理图第 1 页](images/SCH_Schematic1_1-P1_2026-12-07.png) · [原理图第 2 页](images/SCH_Schematic1_2-P2_2026-12-07.png)
- [PCB 布线总览](images/pcb_routed.png)
