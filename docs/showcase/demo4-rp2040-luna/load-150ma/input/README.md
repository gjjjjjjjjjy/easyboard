# 150 mA 工况输入

- `base-native-spec.json`：最终原生运行 `20261210-225926-luna-demo4-v6-modify` 的原规格（指纹 `93de55876bc869a8`）。
- `spec.json`：同一规格，仅设置 `3V3.externalLoadMa=65` mA 和 `VCORE1V1.externalLoadMa=60` mA。
- `parts-base.json`：最终原生运行 `resolve_parts` 的读回器件数据。
- `parts.json`：上述读回数据，只为 U2 的 LCSC C2843335 增加数据手册 ICC5 最大值 `Current - Supply=25 mA`，其余器件字段不变。
- `symbols.json`：最终原生运行 `symbol_geometry` 的读回输入。
- 负载合计：外部等效 65（Qwiic 50 + 板载预留 15）+ Flash ICC5 25 + RP2040 VCORE1V1 60 = 150 mA。

从 EasyBoard 仓库根目录执行：`python3 load-150ma/replay.py`。脚本直接读取此目录的 input 文件并写入 results。
