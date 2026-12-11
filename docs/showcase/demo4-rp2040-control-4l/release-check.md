# 发版核对：usb-control-compact-r11

结果：通过

| 级别 | 编号 | 内容 |
| --- | --- | --- |
| info | R22 | 通孔器件不会被贴片，需自己焊接或另选插件服务：J1、J3 |
| info | R30 | BOM 25 种料：基础库 12、扩展库 13。扩展库每种另收一次换料费，与用量无关（金额以下单页为准）[DFM-02] |
| info | R30 | 扩展库：C778344（C6,C7,C8,C9,C10,C11,C12,C13）；C5209398（C14,C15）；C143135（D1）；C146252（F1）；C5296739（H1）；C165948（J1）；C160404（J2）；C492405（J3）；C25100（R1,R2）；C6855416（U1）；C435835（U2）；C7519（U4）；C20625731（Y1） |
| info | R40 | 3 个过孔有意打在散热焊盘内（U1.57）：核对器件推荐钢网和下单工艺，需要可焊平面时采用填孔、电镀铜盖帽（POFV）[DFM-03] |

来源：板子 usb-control-compact-r11（PCB abefbfb7fb09a027）由运行 `20261211-082519-demo4-usb-control-r2-modify` 生成，规格指纹 657a03b4800b9118，与给定规格一致

下单文件（同目录）：

- usb-control-compact-r11_gerber.zip
- usb-control-compact-r11_BOM.csv
- usb-control-compact-r11_BOM.utf8.csv
- usb-control-compact-r11_CPL.csv
- usb-control-compact-r11_CPL.utf8.csv
- usb-control-compact-r11.356a

说明：Gerber 与钻孔来自编辑器一键导出的默认设置；BOM 与坐标文件的原始文件是 UTF-16，`.utf8.csv` 为同内容的 UTF-8 副本。换料费、贴片类型见 hardware/manufacturing.md 的 DFM-02，盘中孔见 DFM-03，坐标与旋转角见 DFM-05。
