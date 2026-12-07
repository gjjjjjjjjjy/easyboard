# EasyBoard 验收标准与记录

这份文档记录验收条件、验证方法和对应运行结果。表内数据对应 2026-12-07 记录的验证，其中编辑器端使用 macOS 上的嘉立创 EDA 专业版 4.1.126（半离线模式）。 [运行证据](evidence/)

[项目首页](../README.md) · [设计说明](design.md) · [验收项目](#验收项目) · [回归测试](#回归测试) · [复杂板验证计划](#复杂板验证计划)

**进度**　✅ 已达成　🔶 部分达成　🛠 开发中　⏳ 未开始

## 验收项目

| # | 目标 | 验收标准 | 验证方法 | 当前结果 | 状态 |
| --- | --- | --- | --- | --- | --- |
| 1 | 器件选型核对 | 按立创 C 编号取回料号、封装、基础库 / 扩展库、手册链接、参数；拒绝社区伪编号 | `easyboard parts C8734 C84681` | 三块示例板全部料号解析成功（10/10、8/8 种） | ✅ |
| 2 | 设计规格检查 | 运行前指出悬空网络、电源缺电流、无地网络、芯片缺手册引脚名、滤波电容不在芯片功能块；有错误即停止 | `easyboard lint <spec>`；`tests/test_golden.py::LintTest` | 三块示例板 0 错误；构造的缺陷规格报出 L01、L02 | ✅ |
| 3 | 原理图自动绘制 | 按功能块分区；导线交叉 0、导线穿过器件 0、元素重叠 0；符号引脚名与手册一致 | 运行 `build`，读 `report.md` 可读性指标与 `pin_names` 步骤 | 三块板交叉 / 穿过 / 重叠均为 0；引脚名 STM32 与 CH340C 全部一致 | ✅ |
| 4 | 网表回读核对 | 从编辑器导出网表，按连通关系与规格逐脚一致，料号一致 | `verify_netlist` 步骤 | stm32-min 31/31，stm32-ldo 41/41，ch340-usb-serial 39/39；料号不符 0 | ✅ |
| 5 | PCB 规则排布（不用编辑器自动布局） | 规则 P1–P7 全部通过；板框按器件自动确定 | `check_pcb` 步骤、`pcb_preview.png` | 三块板规则全部通过；板框 19×25.5、20×42、29.5×21 mm | ✅ |
| 6 | 电源侧优先与按需铺铜 | 电源树与电流预算检查；电源主干先布，稳压器同网络两脚按焊盘宽度连，报告主干最窄处承载电流；电源只在散热超限 / ≥ 1 A / 指定时铺局部铜皮；底层整板地、顶层空余铺地 | `plan_routing` 步骤、`routing.md`「电源树」 | stm32-ldo：5V 主干 20 mil ≈ 508 mA，3V3 主干 15 mil ≈ 381 mA（设计 300 mA），U2 2↔4 脚 40 mil；AMS1117 0.51 W 在 25 °C 下不需铺铜 | ✅ |
| 7 | 线宽按电流 | 电源线宽 = max(15 mil, IPC-2221×1.5, 1 mm/A)，信号线宽由用户选（≥ 8 mil） | `routing_plan.json` 的 `netProps` | 5V 500 mA → 20 mil，3V3 300 mA → 15 mil，信号 8 mil | ✅ |
| 8 | 固定脚本布线 | 靠在一起的器件横平竖直直连，不行走 45° 夹角，无长斜线；直连线段在最终 PCB 中全部保留；DRC 0 | `pcb_route` 步骤、`routing.md`、`pcb_routed.png` | 直连 10/14/8 条，线段保留 16/16、20/20、10/10；三块 DRC 0；stm32-ldo 信号过孔 15 → 3 | ✅ |
| 8b | 布线后过孔（回流 / 散热） | 两层都有地铜时打地缝合过孔；每块顶层地铜皮至少一个地过孔或地焊盘；散热焊盘按网络处理；DRC 0 | `pcb_stitch` 步骤、`pcb_routed.png` | stm32-min 28 个、ch340 42 个、stm32-ldo 73 个缝合过孔，顶层地铜皮 23 / 37 / 36 块全部接地；稳压器散热片在 3V3 局部铜皮内；三块 DRC 0 | ✅ |
| 3b | 电路库 | 常用电路模板自动计算元件值、只用已核对器件、生成的规格通过检查；电源在线性稳压器与降压芯片间按条件选型 | `easyboard circuit`；`tests/test_circuits.py` | 16 个模板；用 10 个模板拼出的工业节点规格 0 错误，电源树识别两级降压；USB 5 V→3.3 V / 300 mA 选 SY8089 降压、100 mA 选 XC6206 | ✅ |
| 4b | 电源网络仿真 | 由立创参数生成模型，ngspice 直流工作点核对电压、稳压器余量 / 电流 / 功耗、LED 电流、电阻功耗、电容耐压、芯片供电 | `easyboard sim`、`build` 的 `simulate` 步骤 | 三块示例板全部通过；stm32-ldo 3V3 3.300 V、AMS1117 余量 1.67 V、LED 1.31 mA | ✅ |
| 9 | 可复现（换模型结果相同） | 同样的规格与封装焊盘得到同样的排布与布线计划；离线计划与编辑器内运行一致 | `easyboard plan …`；`python3 -m unittest discover -s tests`（golden 测试） | 三块板存档比对通过；离线与编辑器运行连接、形状、过孔、铺铜一致，坐标差 ≤ 0.2 mil | ✅ |
| 10 | 纯文本 / 视觉双通道 | 无图像能力的模型有字符示意图与文字布线结果；有图像能力的模型有原理图 PNG、排布与布线图 | 运行目录中的 `*_preview.md`、`routing.md`、`*.png` | 三块板均生成 | ✅ |
| 10b | 低 token 使用 | 每步一条命令、只打印几行；失败时摘要直接给出关键细节 | `easyboard summary`、`build` 输出 | 一次完整运行输出约 1 KB；Skill 主文件 4.9 KB | ✅ |
| 10c | macOS / Windows / Linux | 同一套代码；路径、编码、客户端与 ngspice 查找兼容三个平台 | `easyboard doctor`、`selftest` | macOS 实测通过；Linux 单元测试与 selftest 通过，客户端查找（PATH / 桌面入口 / 常见目录）、XDG 文档目录（`~/文档`）与 doctor 连接核对通过（EDA 4.1.123）；半离线示例板闭环 22/23 步通过（网表 31/31、PCB DRC 0 错误），末步 project_tree 读本地工程清单，跨机转发时不适用；Windows 代码路径已实现（注册表查找、UTF-8 控制台、ngspice_con），待 Windows 机器实测 | 🔶 |
| 11 | Agent Skill 安装 | 一条命令装入 Claude Code、Codex、OpenCode；格式校验通过 | `easyboard skills validate`；`easyboard skills install --host all` | 三个 Skill 校验通过 | ✅ |
| 11b | 更多宿主与独立运行器 | WorkBuddy：按其 Skill 格式适配，一条命令安装并能跑通示例板；DeepSeek 运行器：不依赖 Agent 宿主，直接调用 DeepSeek API（OpenAI 兼容接口），以 easyboard 命令为工具完成「许愿 → 规格 → 闭环 → 自动调试」 | `easyboard skills install --host workbuddy`；`easyboard agent --model deepseek-chat "需求"` | — | ⏳ |
| 12 | 原位修改 | 不新建工程，在已有板子上更新原理图与 PCB；不删除工程中其他内容 | `build --target modify [--relayout]`、`reroute --spec` | 三块板多次原位修改通过；遇到器件引用丢失可自动修复 | ✅ |
| 13 | 读数据手册（Agent 自带） | 按立创编号下载手册并在本地解析引脚表（不上传），与符号比对，可写入规格 pinNames；读不出时明确提示人工核对 | `easyboard datasheet`、`build` 的 `datasheet_pins` 步骤；`tests/test_datasheet.py` | STM32F103 48/48、ESP32-C3 模组 52/53、SY8089 5/5、SP3485 7/8、CH340C 11/16（差异如实标出）、AMS1117 提示人工核对 | ✅ |
| 14 | 固件编译与烧录 | 从回读网表生成引脚配置、时钟与驱动，完成本地编译和目标板烧录 | 核对编译输出与烧录结果 | — | 🛠 开发中 |
| 15 | 多模型评测 | 同一需求交给多家模型写规格，比较规格检查、离线计划与闭环成功率 | — | 固定脚本已保证「规格相同则结果相同」 | ⏳ |

## 复杂板验证计划

复杂板验收以 MCU 工程为主。每项计划从自然语言需求出发，验证 Agent 能否完成从选型到制造文件的全流程。高速板设计列为后续扩展。

| 板子 | 内容 | 重点考验 |
| --- | --- | --- |
| A 工业采集 / 控制节点 | ESP32-C3 模组；9–24 V 宽压输入降压到 5 V / 3.3 V；RS-485；2 路继电器输出（续流二极管）；4 路光耦隔离输入；I²C 温湿度传感器；USB-C 供电与下载；TVS / ESD 防护；按键与指示灯（约 60–80 个器件） | 多级电源树与降压选型、接口防护、感性负载、模组天线净空、多个连接器分配板边 |
| B 双路电机驱动板 | STM32；12 V 输入；2 路 H 桥电机驱动；电流检测；编码器接口；CAN 收发器；SWD；蜂鸣器 | ≥ 1 A 大电流路径的线宽与铺铜、散热、功率地与信号地、电流采样走线 |
| C 用户已有的真实板子复刻 | 按原板的需求由 Agent 重新设计，与人工设计逐项对比（选型、网表、布局、DRC、复核问题） | 与工程师设计的差距，作为最终验收依据 |

验收时记录器件数、网表一致率、排布规则通过率、DRC、未连接数及电源仿真结果。人工复核记录问题数。Agent 运行记录调试轮次、token 用量和用时，用于比较相同需求的多次运行及不同模型的结果。

为支撑这些板子还需补齐：降压电路模板（电感、反馈分压、自举电容）、接口与防护模板（RS-485、CAN、继电器驱动、光耦输入、TVS）、
模组天线净空规则、更大规模的多页原理图与排布。

## 回归测试

| 用例 | 内容 | 运行 | 记录的结果 |
| --- | --- | --- | --- |
| 1 stm32-min | STM32F103C8T6 最小系统：去耦、BOOT0 下拉、指示灯、SWD | `easyboard build examples/stm32-min/spec.json --decide agent` | 网表 31/31；规则 7/7；直连 10 条（直线 7）；DRC 0。[证据](evidence/stm32-min/report.md) |
| 2 stm32-ldo | 用例 1 + 5V 输入、AMS1117-3.3 稳压、电流与分区铺铜 | `easyboard build examples/stm32-ldo/spec.json --decide agent` | 网表 41/41；规则 8/8；直连 14 条（直线 11）；电源主干先布、瓶颈核对通过；地缝合过孔 73；DRC 0。[证据](evidence/stm32-ldo/report.md) |
| 3 ch340-usb-serial | Type-C 转 TTL 串口：CH340C、CC 下拉、VBUS 电容、电源灯、排针 | `easyboard build examples/ch340-usb-serial/spec.json --decide agent` | 网表 39/39；规则 5/5；直连 8 条（直线 7）；DRC 0。[证据](evidence/ch340-usb-serial/report.md) |
| 4 离线回归 | 三块板的排布与布线计划、直连规则、过孔规则、电源策略、仿真、规格检查 | `easyboard selftest` | 41 项通过 |

用例 1–3 需要打开嘉立创 EDA 专业版桌面客户端。用例 4 可离线运行。

## 已知限制

- 布线引擎只用于直连之后剩下的连接；USB 差分对、晶振、大电流回路目前不做专门处理，下单前需人工复查（见 [routing-guide.md](../easyboard/skills/easyboard/references/routing-guide.md) 第 3.5 节）。
- 连接器 Type-C 的一个地焊盘（B1A12）因空间不够没有打过孔，由顶层地覆铜连通（DRC 无未连接）。
- 原理图中跨功能块的信号仍用网络标签；同一功能块内相邻引脚都接串联器件时，部分改用标签。
