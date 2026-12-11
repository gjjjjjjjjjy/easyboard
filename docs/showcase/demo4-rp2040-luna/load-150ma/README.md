# 150 mA 负载复算

实际输入：`input/spec.json`、`input/parts.json`、`input/symbols.json`。结果：`results/sim.json`、`results/sim.md`、`results/sim.cir`、`results/sim.log`。

工况：外部等效 65（Qwiic 50 + 板载预留 15）+ Flash ICC5 25 + RP2040 VCORE1V1 60 = 150 mA。仿真电流预算读回 150.0 mA / 150 mA，3V3 为 3.300 V，VBUS 为 4.985 V，VCORE1V1 为 1.100 V。页面保留逐项结果及可复跑脚本。
