<h1 align="center">EasyBoard · 易板</h1>

<p align="center"><strong>从一句硬件需求，到可编辑的嘉立创 EDA 工程。</strong></p>

<p align="center">#嘉立创EDA AI生态热身赛 · #嘉立创EDA CLI API AI硬件开发工具生态热身赛</p>

![EasyBoard Agent 正在对照原理图布置并检查 PCB](docs/assets/easyboard-agent-cover.webp)

<p align="center">
  <a href="https://gjjjjjjjjjy.github.io/easyboard">在线展示</a> ·
  <a href="#快速上手">快速上手</a> ·
  <a href="#工作流程">工作流程</a> ·
  <a href="#项目文档">项目文档</a> ·
  <a href="https://github.com/gjjjjjjjjjy/easyboard/issues">提交反馈</a>
</p>

EasyBoard 是面向中小型板卡的通用硬件设计 Agent，适用于传感器与采集板、接口转换板、MCU 控制板等。说明功能、供电、接口和尺寸约束，Agent 就能调用立创器件库完成选型，把方案写成设计规格，再通过嘉立创 EDA 专业版的内置 CLI 绘制原理图、布局布线并导出制造文件。

**模型负责理解需求和制定方案，程序负责执行和核对。** 模型把方案写进 `spec.json`。选型、引脚和连接关系都有独立的核对步骤。检查发现问题时，运行摘要会指出受影响的器件、网络或规则，Agent 可以据此修改规格并重新执行。

## 工作流程

```mermaid
flowchart LR
    A["硬件需求"] --> B["Agent 选型与规格"]
    B --> C["EasyBoard 执行与核对"]
    C --> D["可编辑工程与制造文件"]
    C -->|核对发现问题| B
```

| 阶段 | 执行与核对 |
| --- | --- |
| 器件选型 | 查询立创料号、封装和基础库归属。本地解析数据手册，与符号引脚及规格核对。 |
| 原理图 | 按功能块绘制原理图，回读编辑器网表，与规格逐脚核对连通关系。 |
| 电源设计 | 根据电源树和负载预算计算线宽。用 ngspice 核对电压、稳压器压差余量和功耗，并按规格做器件降额核对。 |
| PCB | 按规则摆放器件和确定板框，优先布电源主干及适合直连的网络，再由编辑器布线引擎处理余下连接，最后回读连通性和 DRC。 |
| 导出 | 生成 Gerber、BOM、坐标文件和 IPC 网表，核对板框、位号及网络，再交给用户。 |

对于相同的规格、封装数据和参数，`easyboard plan` 可以离线复现排布与布线计划。运行记录同时提供文字摘要和原理图、PCB 预览，纯文本模型也能从摘要定位问题。

## 快速上手

需要 **Python 3.10+** 和 **嘉立创 EDA 专业版桌面客户端 4.1.70+**。真实闭环在 macOS 的 EDA 4.1.126 半离线模式上验证。Linux 已验证客户端连接和大部分闭环步骤，Windows 已实现适配路径，待实机验证。启用电源仿真需安装 ngspice。

### 1. 安装并检查环境

打开嘉立创 EDA 专业版，在终端安装 EasyBoard 并检查连接。

```sh
git clone https://github.com/gjjjjjjjjjy/easyboard.git
cd easyboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[preview]"
easyboard doctor
```

Windows PowerShell 用 `py -m venv .venv` 创建环境，用 `.\.venv\Scripts\python.exe -m pip install -e ".[preview]"` 安装，随后用 `.\.venv\Scripts\easyboard.exe doctor` 检查环境。`[preview]` 用于生成预览图。

### 2. 安装 Agent Skill

```sh
easyboard skills install --host all
```

`all` 安装到 Claude Code 和 Codex 的 Skill 目录，OpenCode 也会读取这两处。可以用 `--host codex`、`--host claude-code` 或 `--host opencode` 选择单个宿主。`--scope project` 可把 Skill 安装到当前项目。安装包同时包含 EasyBoard Skill 和两项嘉立创 EDA Skill。 [第三方 Skill 声明](easyboard/skills/third_party/NOTICE.md)

在 Agent 里描述功能、供电、接口与机械约束。

> 请设计一块双层传感器板，5 V 供电，预留 I²C 和调试接口，优先用立创基础库器件。先确认会影响器件和板框的条件，再给出选型及规格。

### 3. 从已有规格运行

有设计规格时，可直接检查并运行硬件闭环。建议先用 `lint` 验证结构，再执行 `build`。 [设计规格格式](easyboard/skills/easyboard/references/spec-format.md)

```sh
easyboard lint spec.json
easyboard build spec.json --decide agent
```

`--decide agent` 让程序采用默认运行目标、布线风格与信号线宽。要在现有工程原位修改，使用 `--target modify`。 [运行参数与原位修改](docs/design.md#3-与用户的交互约定)

<details>
<summary>客户端连接与电源仿真设置</summary>

- **电源仿真** · macOS 可用 `brew install ngspice`，Linux 可用发行版的 `ngspice` 软件包，Windows 安装控制台版 `ngspice_con.exe`。 [ngspice 下载说明](https://ngspice.sourceforge.io/download.html)
- **编辑器没启动或没窗口** · 运行 `easyboard doctor --fix`，它会诊断连接、工程目录和运行模式，按情况启动客户端或新开窗口。客户端卡住时可用 `easyboard doctor --restart`，该命令仅在无用户窗口时重启。
- **器件库或工程不可访问** · 使用半离线模式，让工程保存在本机并通过在线器件库查询符号与封装。`doctor` 会显示当前模式。Agent 宿主需要访问工程目录和本地客户端连接，macOS 还可能需要为宿主打开「文稿」访问权限。
- **工程被占用** · 确认同一工程当前执行的任务已结束，关闭编辑器里同一块 PCB 的标签页。`easyboard inspect` 可只读查看布局与 DRC。上次运行遗留的会话可通过 `easyboard doctor --fix` 排查。
- **找不到命令或 Skill** · 在仓库中安装 EasyBoard 并激活虚拟环境，或用 `python -m easyboard`。确认 `skills install` 的 `--host` 与实际使用的宿主一致。

| 环境变量 | 指定内容 |
| --- | --- |
| `EASYBOARD_CLI` | 嘉立创 EDA 专业版的可执行文件路径 |
| `EASYBOARD_PROJECT_ROOT` | 本地工程目录。默认读取客户端 `config.json` 的 `APP_PROJECT_DIR`，Linux 按 XDG 文档目录定位。 |
| `EASYBOARD_NGSPICE` | ngspice 的可执行文件路径 |

</details>

## 工具与产物

| 需要做的事 | 命令 |
| --- | --- |
| 查候选器件、核对立创料号和符号引脚 | `parts --search`、`parts`、`common`、`pins` |
| 解析手册及写入规格引脚名称 | `datasheet`、`datasheet --spec spec.json --ref U1` |
| 查电路模板、选电源方案和做工程计算 | `circuit list`、`circuit add`、`circuit power`、`calc` |
| 核查规格、做降额核对和电源仿真 | `lint`、`lint --parts`、`sim` |
| 查看工艺参数、离线计算排布布线 | `fab`、`plan --footprints` |
| 读运行摘要和已有 PCB 状态 | `summary`、`boards`、`inspect` |
| 原位重布或导出制造文件 | `reroute`、`release` |
| 运行离线自检 | `selftest` |

在子命令后加 `--help` 可查看参数，运行 `build` 时加 `--verbose` 可查看完整步骤摘要。需要在任意目录运行时，可用 `pipx install -e .` 或 `uv tool install -e .` 从当前仓库安装。

每次运行在 `runs/<时间>-<工程>/` 写入记录。

| 文件 | 用途 |
| --- | --- |
| `report.md`、`report.json`、`steps/*.json` | 检查结果、每步输入输出和耗时 |
| `netlist.enet`、`schematic.png`、`schematic_preview.md` | 回读网表、原理图及文字预览 |
| `pcb_preview.png`、`pcb_preview.md`、`pcb_routed.png` | 器件排布与布线预览 |
| `routing.md`、`routing_plan.json`、`pcb_rules.json` | 直连、过孔、铺铜、线宽、规则依据与读回结果 |
| `sim/sim.md`、`sim/sim.cir` | 电源仿真报告和 ngspice 网表 |
| `release/` | Gerber、BOM、坐标文件和 IPC 网表 |

## 项目文档

| 想了解 | 文档 |
| --- | --- |
| Agent 与固定程序怎样分工，如何保证可复现 | [设计说明](docs/design.md) |
| 怎样描述器件、网络、功能块及机械约束 | [设计规格格式](easyboard/skills/easyboard/references/spec-format.md) |
| 排布、布线、线宽、覆铜和丝印按什么准则计算 | [布局与布线规则](easyboard/skills/easyboard/references/layout-rules.md) |
| 怎样在本地解析手册与核对引脚 | [数据手册解析](docs/datasheet.md) |
| 已验证哪些能力，复杂板怎么验收 | [验收标准与记录](docs/acceptance.md) |
| 电源、接口、传感器与可制造性知识 | [硬件知识索引](easyboard/skills/easyboard/references/hardware/index.md) |

当前硬件流程重点验证**双层板**。四层及六层板的叠层、布线和高速专项规则列在路线图中。 [路线图](docs/design.md#13-路线图)

**固件编译与烧录（开发中）**。计划从回读网表生成引脚配置、时钟与外设初始化代码，在本地编译，再将固件烧录到目标板。

## 反馈与许可

欢迎交流器件选型、原理图、布局布线与上手体验。报告问题时，可附上平台、客户端版本、失败步骤的摘要和最小复现规格。 [GitHub Issues](https://github.com/gjjjjjjjjjy/easyboard/issues)

EasyBoard 是基于嘉立创 EDA 专业版官方内置 CLI 的第三方社区项目，参加嘉立创 EDA AI 硬件开发工具生态热身赛。项目采用 Apache-2.0 许可证，随附的第三方 Skill 保留各自的许可证。 [项目许可证](LICENSE) · [第三方声明](easyboard/skills/third_party/NOTICE.md)
