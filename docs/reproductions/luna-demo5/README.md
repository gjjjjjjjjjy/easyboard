# Luna 独立复跑 · 四层 CAN / RS-485 排障板

这份硬件来自 GPT-6 Luna 的独立工程。它与 [DeepSeek 的展示版](../../showcase/demo5-bus-workbench-4l/index.html) 共用一句需求和 EasyBoard Skill。Luna 选择一路 CAN、一路半双工 RS-485、USB-UART、五颗状态灯与两只按键。板框 64 × 70 mm，47 件，少于原来约 100 件的预期。协议解析、固件和打样尚未验证。

最终原生 DRC 为 0。导出的四层 Gerber 与钻孔、25 行 BOM、47 行坐标、39 个命名网络来自同一次发版。最后一次修改在原生工程中移除了误打在 USB 插座 J1.16 上的过孔。该次修改未通过 `build/modify` 写入同一运行目录，发版工具保留了 R91 提示，不能据此从规格重建完全相同的铜线。

## 可复查的制造证据

- [原生 Gerber 与钻孔](release/Board1_gerber.zip)、[BOM](release/Board1_BOM.utf8.csv)、[贴装坐标](release/Board1_CPL.utf8.csv)、[IPC 网表](release/Board1.356a)。
- [晶振局部地结果](validation_crystal_return.json)。从顶层铜图精确扣除 U1.8 的长圆焊盘以后，两只负载电容的地仍相通，同时与主地断开。测量窗口内，顶层局部地到主地最小间隔为 0.28448 mm，第一内层为 0.51308 mm。
- [USB 座焊盘结果](validation_j1_cam.json)。J1.13 至 J1.16 由顶层实铜连通，J1.16 中心没有钻孔。

在安装含 CAM 依赖的 EasyBoard 环境中，在本目录运行以下命令即可直接重读同一份制板图。二者都只读文件。

```sh
python validation_crystal_return.py
python validation_j1_cam.py
```

两个模型均接受过针对实际产物的监督反馈。这组试验能验证工作流的跨模型复用；样机功能与无人监督成功率需要另行测试。
