# 发版核对：Board1

结果：通过

| 级别 | 编号 | 内容 |
| --- | --- | --- |
| info | R22 | 通孔器件不会被贴片，需自己焊接或另选插件服务：H1、J1、J2、JP1 |
| info | R30 | BOM 12 种料：基础库 7、扩展库 5。扩展库每种另收一次换料费，与用量无关（金额以下单页为准）[DFM-02] |
| info | R30 | 扩展库：C2691448（H1）；C165948（J1）；C474921（J2）；C492401（JP1）；C293966（U3） |

下单文件（同目录）：

- Board1_gerber.zip
- Board1_BOM.csv
- Board1_BOM.utf8.csv
- Board1_CPL.csv
- Board1_CPL.utf8.csv
- Board1.356a

说明：Gerber 与钻孔来自编辑器一键导出的默认设置；BOM 与坐标文件的原始文件是 UTF-16，`.utf8.csv` 为同内容的 UTF-8 副本。换料费、贴片类型见 hardware/manufacturing.md 的 DFM-02，盘中孔见 DFM-03，坐标与旋转角见 DFM-05。
