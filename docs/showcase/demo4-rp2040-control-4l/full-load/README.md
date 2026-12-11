# 同版独立满载复算

此工况从 `20261211-082519-demo4-usb-control-r2-modify` 的原生 ngspice 输入派生，保留原电路与 150 mA 的 3V3 外部负载、16.6 mA 的 1V1 外部 VCORE 负载。原生模拟器对 U3 Flash 没有电流参数，按设计预算分摊电流；本复算按实际 BOM 的 W25Q128JVSIQ（LCSC C97521）页编程最大电流 ICC5=25 mA 重算。厂商 [W25Q128JV 数据手册页面](https://www.winbond.com/hq/support/documentation/?__locale=en&category=%2F.categories%2Fresources%2Fdatasheet%2F&family=%2Fproduct%2Fcode-storage-flash-memory%2Fserial-nor-flash%2Findex.html&line=%2Fproduct%2Fcode-storage-flash-memory%2Findex.html&pno=W25Q128JV) 的表列页编程电流上限 25 mA。

同时计入 RP2040 VCORE 16.6 mA、IOVDD 4.3 mA、USB 2 mA、ADC 0.2 mA、VREG 静态 1 mA、两条 2.2 kΩ I²C 上拉保持低电平、两颗 LED 的实际支路电流，以及 LDL1117 静态电流 0.5 mA。

复跑命令（ngspice）：

```sh
ngspice -b full-load.cir
```

本次输出：3V3 输出 204.7459 mA，USB 输入 206.046 mA，3V3=3.300000 V，1V1=1.100000 V，5V=4.825461 V，VBUS=4.979395 V。模型给出稳态直流工作点；它不覆盖 USB 通信、瞬态启动、热插拔和实物温升。完整输入与原始日志分别见 `full-load.cir` 和 `full-load.log`。
