# 发版核对：BoardRevC

结果：通过

| 级别 | 编号 | 内容 |
| --- | --- | --- |
| info | R22 | 通孔器件不会被贴片，需自己焊接或另选插件服务：J1、J2、J3、J4、J5、J6、J7、JP1、JP2、JP3、JP4、JP5、TP1、TP2、TP3、TP4 |
| info | R30 | BOM 38 种料：基础库 16、扩展库 22。扩展库每种另收一次换料费，与用量无关（金额以下单页为准）[DFM-02] |
| info | R30 | 扩展库：C602037（C30）；C53084449（C31）；C357965（D1）；C2687116（D2）；C2977575（D3）；C343998（D7）；C207036（F1）；C135346（F2,F3,F4,F5,F6,F7）；C2988369（J1）；C474893（J2,J3,J4,J5）；C492404（J6）；C2691448（J7）；C492401（JP1,JP2,JP3,JP4,JP5）；C48689554（L1）；C421657（R6,R7,R8,R9）；C13187（R34）；C492400（TP1,TP2,TP3,TP4）；C8734（U1）；C1543812（U3）；C12368（U7）；C3200405（U8）；C6346160（Y1,Y2） |
| info | R30 | C602037（C30）可换成基础库 C45783 CL21A226MAQNNNE（X5R ±20% 25V）：同值同封装，省一种换料费（原件不在常用器件表，耐压 / 介质 / 功率需自己核对） |

来源：板子 BoardRevC（PCB 8173bdc99a063be2）由运行 `20261211-144128-demo5-bus-workbench-4l-r3-modify` 生成，规格指纹 ec9f7ec036431d41，与给定规格一致

下单文件（同目录）：

- BoardRevC_gerber.zip
- BoardRevC_BOM.csv
- BoardRevC_BOM.utf8.csv
- BoardRevC_CPL.csv
- BoardRevC_CPL.utf8.csv
- BoardRevC.356a

说明：Gerber 与钻孔来自编辑器一键导出的默认设置；BOM 与坐标文件的原始文件是 UTF-16，`.utf8.csv` 为同内容的 UTF-8 副本。换料费、贴片类型见 hardware/manufacturing.md 的 DFM-02，盘中孔见 DFM-03，坐标与旋转角见 DFM-05。
