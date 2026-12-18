<h1 align="center">EasyBoard：硬件全流程 Agent</h1>

<p align="center"><strong>许愿式做硬件</strong> · 从一句话到可编辑的嘉立创 EDA 工程</p>

<p align="center">#嘉立创EDA AI生态热身赛 · #嘉立创EDA CLI API AI硬件开发工具生态热身赛</p>

[![EasyBoard Agent 对照原理图布置并检查 PCB，点击查看项目展示](docs/assets/easyboard-agent-cover.webp)](https://gjjjjjjjjjy.github.io/easyboard/)

<p align="center">
  <a href="https://gjjjjjjjjjy.github.io/easyboard/"><strong>在线展示 ↗</strong></a> ·
  <a href="#快速上手"><strong>快速上手</strong></a> ·
  <a href="#工作流程">工作流程</a> ·
  <a href="#项目文档">项目文档</a>
</p>

**告诉 EasyBoard 这块板子要做什么。** Agent 制定方案、核对立创料号，在嘉立创 EDA 专业版中绘制原理图和 PCB，调用 ngspice 做电源仿真。发现问题后，它会回到原工程修改，重新读取实际连线、铜层和检查结果。

| 你拿到的成果 | 可以继续做什么 |
| :--- | :--- |
| **可编辑工程**　原理图、PCB、设计规格 | 在嘉立创 EDA 里查看每根线，或让 Agent 接着改同一块板 |
| **检查记录**　网表、电源仿真、DRC、评审清单 | 查到具体位号、网络和复测依据，换一轮对话也能继续 |
| **制造文件**　Gerber、BOM、坐标、IPC 网表 | 对照同一版 PCB 核实下单文件和装配信息 |

> [!NOTE]
> 硬件设计到制造文件导出已跑通。**软件编写、固件编译与烧录仍在开发中**。后续计划根据引脚配置生成软件，接入本地编译、烧录和自动调试。[路线图](docs/design.md#13-路线图)

## 按任务调用

从零开始时，把用途和几条关键要求告诉 Agent 就够了。

> 我想做一块 5 V 供电的双层温湿度采集板，给外接传感器留个 I²C 口，再留一个调试口。优先用立创基础库，小一点。影响选型和尺寸的地方先问我，做完给我下单文件。

已有工程可以从中间接手。四个入口都保留**电气预审和产物复审**。

| 要做什么 | DeepSeek Harness 示例 | CLI 参数 |
| --- | --- | --- |
| 设计整板 | `/easyboard 设计一块 USB-C 供电的温湿度采集板` | `--stage board`（默认） |
| 仅原理图 | `/easyboard-schematic 画温湿度采集电路，保留下载接口` | `--stage schematic` |
| 仅布局 | `/easyboard-layout 按 spec.json 放置器件，接口朝板外` | `--stage layout` |
| 仅布线 | `/easyboard-route 保留现有布局，完成布线和回流检查` | `--stage route` |

在 Codex 中把入口前的 `/` 换成 `$`，例如 `$easyboard-layout`。单阶段任务到指定阶段就停止，整板任务继续到发版。[安装 Skill](#快速上手) · [直接用命令行](#命令示例)

**接着改已有的板子**　用 `project.name` 和 `project.board` 指向原板。布局和布线读取同版规格与已有原理图。单独布线保留器件坐标，重建铺铜与信号走线。重排已有 PCB 时，先确认允许清除旧板框和铜线，再使用 `--target modify --relayout`。

## 工作流程

![方案选型与电气预审 → 绘图布线 → 回读复审 → 工程交付。发现问题，回到原板修改并复测。](docs/assets/easyboard-workflow.svg)

**模型**理解需求，决定方案，把选型、引脚、网络和布局意图写入 `spec.json`，遇到异常时分析原因、选择改法。**EasyBoard** 负责电气设计、布局策略、关键走线与回流分析，依据复审结果迭代方案。**嘉立创官方 API** 负责查器件、操作编辑器、运行原生检测和读回设计数据。

用同一份规格、封装数据和运行参数，`easyboard plan` 可以离线复现排布与布线计划。评审时既能看图，也能读文字摘要。

<details>
<summary><strong>展开查看每一步的分工与检查项</strong></summary>

| 阶段 | Agent 做什么 | 程序执行和核对什么 |
| --- | --- | --- |
| 需求与方案 | 拆解功能、供电、接口和尺寸，追问会影响方案的条件。 | 查找客户端、运行模式和工程目录。 |
| 选型与规格 | 根据输入范围、电流、散热和封装定方案，把立创料号、引脚、网络和功能块写进 `spec.json`。 | 核对料号、封装及基础库归属，按电路模板算元件值，检查悬空网络、电流预算和引脚名。 |
| 原理图与仿真 | 根据网表、数据手册和仿真结果复核方案。 | 按功能块绘图，回读网表逐脚校验。用 ngspice 检查电压、压差余量、功耗、LED 电流等，另做器件降额核对。 |
| PCB 与发版 | 根据报告调整功能分组、连接器朝向和机械约束。 | 排布器件，规划关键走线、电源主干、铺铜和过孔，回读实际铜线、连通性及 DRC，导出并核对制造文件。 |
| 独立评审 | 新板和电气改版先做独立预审。构建后，主 Agent 按改动派遣电气、PCB 和验证角色，根据确认的缺陷修订设计并重跑。 | `easyboard review` 整理规格、符号和同一版次的网表、PCB 读回及发版来源，供各角色按用户需求查证。 |
| 软件与固件 · 开发中 | 根据硬件规格编写应用逻辑，按编译和烧录报告定位问题。 | 计划从回读网表生成引脚配置、时钟和外设初始化，接入本地编译和目标板烧录。 |
| 自动调试 | 读失败摘要，修正规格或方案后重跑。 | 写入各步骤的输入输出、失败原因和位置，保留文字版与图形版检查资料。硬件阶段已接入。 |

</details>

### 跨轮评审

新板和电气改版先做电气预审。构建后，主 Agent 根据改动安排电气、PCB 和验证角色独立复核。宿主缺少子 Agent 工具时，主 Agent 逐项自查，并标明「待独立评审」。

**如果插座挡住了旁边的跳帽，DRC 也可能是零。** 主 Agent 记下位号、插拔方向和复测方法。下一轮按 PCB 编号找回记录，对照机械图核实净距，补上本版测量依据后再标记为已复测。

```sh
easyboard review "runs/本次构建目录" --brief
```

每页显示 6 条，加 `--page 2` 继续查看。`handoff.md` 汇总全部条目，`findings.json` 保存通过 `--finding` 和 `--resolve` 登记的问题与复测依据。[多 Agent 工作流](docs/design.md#22-多-agent-工作流) · [独立设计评审](easyboard/skills/easyboard/references/design-review.md)

## 快速上手

**安装工具** → **接入 Agent** → **离线试排或连接编辑器**

### 1. 环境与安装

需要 **Python 3.10+** 和 **嘉立创 EDA 专业版桌面客户端 4.1.70+**。启动编辑器并使用半离线模式，工程写入本机，器件库在线查询。安装 ngspice 后可启用电源仿真。 [嘉立创 EDA 专业版下载](https://lceda.cn/page/download)

| 平台 | 实测情况 |
| --- | --- |
| macOS | 嘉立创 EDA 专业版 4.1.126 半离线模式完成硬件闭环。 |
| Linux | 完成客户端定位、XDG 文档目录和连接验证。4.1.123 的半离线运行记录为 22/23 步，末步工程清单核对需要在工程所在机器完成。 |
| Windows | 已实现客户端和文档目录查找、UTF-8 控制台及 ngspice 控制台版适配，待完整实机闭环。 |

选择系统，展开安装步骤。`preview` 用于生成预览图，`cam` 用于铜层几何与 Gerber 分析。`pdfplumber` 随主程序安装，数据手册在本地解析。

<details>
<summary><strong>macOS 安装</strong></summary>

```sh
git clone https://github.com/gjjjjjjjjjy/easyboard.git
cd easyboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[preview,cam]"
easyboard doctor
```

</details>

<details>
<summary><strong>Windows 独立安装</strong></summary>

安装 Git 和 Python 3.10+，打开 Windows 版嘉立创 EDA 专业版并切到半离线。以下命令在 PowerShell 执行。

```powershell
git clone https://github.com/gjjjjjjjjjy/easyboard.git
Set-Location easyboard
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[preview,cam]"
$env:Path = (Resolve-Path .\.venv\Scripts).Path + [IO.Path]::PathSeparator + $env:Path
easyboard.exe lint examples/stm32-min/spec.json
easyboard.exe doctor
```

使用 DeepSeek Harness 时，安装 Node.js 24.9+，在同一个 PowerShell 窗口执行下面两条命令。进入会话后输入 `/easyboard` 加一句画板需求。 [DeepSeek Harness 官方启动说明](https://github.com/deepseek-ai/deepseek-harness#run-from-npm)

```powershell
easyboard.exe skills install --host dsh
npx.cmd @deepseek-ai/dsh web
```

</details>

<details>
<summary><strong>Linux 独立安装</strong></summary>

安装 Git 和带 `venv` 的 Python 3.10+。Debian 或 Ubuntu 缺少 `venv` 时安装 `python3-venv`。打开对应架构的 Linux 版嘉立创 EDA 专业版并切到半离线。

```bash
git clone https://github.com/gjjjjjjjjjy/easyboard.git
cd easyboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[preview,cam]"
easyboard lint examples/stm32-min/spec.json
easyboard doctor
```

使用 DeepSeek Harness 时，安装 Node.js 24.9+，在已激活 EasyBoard 环境的终端执行下面两条命令。进入会话后输入 `/easyboard` 加一句画板需求。 [DeepSeek Harness 官方启动说明](https://github.com/deepseek-ai/deepseek-harness#run-from-npm)

```bash
easyboard skills install --host dsh
npx @deepseek-ai/dsh web
```

</details>

需要从任意目录执行时，可在仓库根目录用 `pipx install -e ".[preview,cam]"` 或 `uv tool install -e ".[preview,cam]"` 安装到独立的工具环境。

### 2. 让 Agent 找到 EasyBoard

安装到多个宿主时运行以下命令。

```sh
easyboard skills install --host all
```

`all` 安装到 Claude Code、Codex 和 DeepSeek Harness 的 Skill 目录。OpenCode 读取 Claude Code 与 Codex 的目录，也可使用 `--host opencode` 单独安装。`--scope project` 安装到项目的宿主目录。EasyBoard 随包附带嘉立创官方的 `easyeda-cli` 和 `easyeda-schematic-review`。 [第三方 Skill 声明](easyboard/skills/third_party/NOTICE.md)

只使用 **DeepSeek Harness** 时，安装 Node.js 24.9+，在已激活虚拟环境的终端中运行以下命令。已按上方步骤启动 DSH 的用户可直接[按任务调用](#按任务调用)。

```sh
easyboard skills install --host dsh
npx @deepseek-ai/dsh web
```

用户级目录为 `~/.dsh/skills`。设置 `DSH_HOME` 时使用其下的 `skills`。加 `--scope project` 时使用项目的 `.dsh/skills`。在已能运行 `easyboard` 的环境中启动 `dsh`，在会话里输入 `/easyboard` 加一句画板需求，也可以直接描述需求让宿主自动选择 Skill。 [DeepSeek Harness Skill 发现规则](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.zh.md#根目录与优先级)

### 3. 从规格运行

**先离线试排。** 在仓库根目录用内置示例检查规格，再用随附的封装数据生成排布计划。这两条命令无需打开编辑器。示例只用于熟悉流程，实板装配还要核对当前封装外形和机械图。

```sh
easyboard lint examples/stm32-min/spec.json
easyboard plan examples/stm32-min/spec.json --stage placement --footprints tests/fixtures/stm32-min.footprints.json --out placement.json
```

**再写入嘉立创 EDA。** 启动客户端并确认目标工程。首次整板构建可用下面的命令。已有同名工程时，默认行为会在其中新建板子，继续修改原板请显式指定 `--target modify`。

```sh
easyboard build examples/stm32-min/spec.json --decide agent
```

单独布局的调用示例为 `easyboard build spec.json --stage layout --decide agent`。按实际项目填写[设计规格](easyboard/skills/easyboard/references/spec-format.md)。

| 参数 | 选项 | `--decide agent` 的默认行为 |
| --- | --- | --- |
| `--target` | `new-project` 新建工程、`new-board` 在已有工程中新建板子、`modify` 原位修改 | 整板默认在已有工程中新建板子，工程不存在时新建工程 |
| `--route-style` | `chamfer45`、`orthogonal`、`free45`、`free90` | `chamfer45` |
| `--signal-width` | 信号线宽，单位 mil，最小 8 | 规格中的线宽，缺省 8 mil |

希望逐项选择时用 `--decide user`。Agent 重跑本次新建的板时，将 `project.board` 对准摘要中的实际板名，再用 `--target modify`。需要重新排布 PCB 时加 `--relayout`。 [运行参数与原位修改](docs/design.md#3-与用户的交互约定)

<details>
<summary>客户端环境、ngspice 与排查方法</summary>

macOS 可用 `brew install ngspice`。Linux 可使用 `sudo apt install ngspice`、`sudo dnf install ngspice` 或 `sudo pacman -S ngspice`，按发行版选择。Windows 安装后将 `ngspice_con.exe` 所在目录加入 PATH，也可设置 `EASYBOARD_NGSPICE`。 [ngspice 下载](https://ngspice.sourceforge.io/download.html)

**调用嘉立创官方 NGspice 扩展**　`build` 和默认的 `sim` 使用独立 ngspice。单独复核电源工作点时还可选用[官方扩展](https://github.com/easyeda/eext-simulation-with-ngspice)。

- **自动核对**　`easyboard sim spec.json --lceda-extension /path/to/simulation-with-ngspice`。使用 Node.js 执行该目录下的官方 JS 和 WASM，请只指定自己信任的扩展根目录，里面应有 `extension.json` 和 `iframe/wasm/`。加 `--parts parts.json` 可离线运行。结果见 `sim.json` 和 `sim.md`。
- **在编辑器里查看**　先在专业版中打开同名工程和官方扩展的 NGspice 仿真面板，保存面板内需要保留的内容，再运行 `easyboard sim spec.json --lceda-panel`。它将额定输入单点 DC 网表发到编辑器公共消息主题，订阅者可见，已打开的面板会替换当前网表。命令仅报告发布状态，结果在面板核对。支持手动导入输出的 `sim-panel.cir`。

两种入口均使用规格和器件参数生成的电源模型。工作点通过只覆盖所列负载和检查项，时序、启动浪涌与高速信号需另行分析。

| 环境变量 | 指定内容 |
| --- | --- |
| `EASYBOARD_CLI` | 编辑器可执行文件。macOS 常见路径为 `/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro`，Windows 常见路径为 `C:\Program Files\lceda-pro\lceda-pro.exe`，Linux 支持 PATH、桌面入口及常见安装目录。 |
| `EASYBOARD_PROJECT_ROOT` | 工程目录。默认读取编辑器 `config.json` 中的 `APP_PROJECT_DIR`。Linux 按 XDG 文档目录解析，中文系统常见 `~/文档`。 |
| `EASYBOARD_NGSPICE` | ngspice 可执行文件路径。Windows 使用控制台版 `ngspice_con.exe`。 |

| 现象 | 排查和处理 |
| --- | --- |
| macOS 提示 `LCEDA-Pro/logs` 写权限不足或 `EPERM` | 先用 `easyboard doctor` 定位受限路径。共享日志保持私有，仅授权目标工程所需的访问。权限不足时保留原生待验证状态。 |
| `ENV_BLOCKED` | 用 `easyboard doctor` 确认缺少的工程目录访问或本地客户端连接权限，按宿主的授权方式放行对应操作。 |
| 查到的器件符号或封装异常 | 用 `doctor` 检查运行模式。全离线使用本地器件库。网络可用时用 `doctor --fix` 切到半离线。 |
| 客户端进程还在，窗口打不开 | 用 `easyboard window` 新开窗口，或用 `doctor --fix` 检查与启动。客户端卡住时可用 `doctor --restart`，它要求没有用户打开的窗口。 |
| Agent 找不到命令或 Skill | 激活虚拟环境，或在仓库中用 `python3 -m easyboard`。确认 `skills install --host` 对应实际宿主。 |
| 命令被中途终止 | 检查宿主的命令超时。按布线规模为 `build` 留出运行时间。 |
| `PROJECT_BUSY`、`notLoaded`、要求激活图页 | 查看是否有其他任务正在同一工程运行，或有用户窗口打开同一 PCB。当前任务结束并关闭相应图页后，再用 `doctor --fix` 检查残留会话。只读检查 PCB 用 `easyboard inspect`。 |
| `SESSION_CLOSED` | 检查同一运行是否被其他客户端操作关闭，按摘要确认状态后重跑。同一工程的运行按顺序执行。 |

</details>

## 功能一览

**1,015 个常用器件**　·　**16 个电路模板**　·　**4 个 Skill 入口**

适合以 MCU 为核心的中小型控制板、传感器与采集板、USB 转接与调试工具、电源模块和物联网节点。设计规格支持 **2 / 4 / 6 / 8 层**。多层板按实际叠层核对信号层、参考地、内层载流和制造文件。[多层板硬件资料](easyboard/skills/easyboard/references/hardware/multilayer.md) · [多层板设计](docs/design.md#多层板设计)

<details>
<summary><strong>选型与电路设计</strong></summary>

| 功能 | 实现细节 | 命令 |
| --- | --- | --- |
| 立创选型 | 按关键词查候选，按 C 编号核对型号、符号、封装和基础库 / 扩展库，筛除社区伪编号。 | `parts --search`、`parts`、`pins` |
| 数据手册 | 下载 PDF 后在本地提取引脚编号、名称、类型和可识别的复用功能，与编辑器符号比对，支持写入规格 `pinNames`。摘要标出待人工核对的引脚。 | `datasheet` |
| 常用器件表 | 收录 1,015 个已从器件库核对的常用器件，基础库优先。包括 E24 电阻、常用电容、二极管、TVS、MOSFET、晶振、磁珠、保险丝、连接器、运放和接口芯片，并提供可用的符号脚序。 | `common` |
| 电路模板 | 16 个模板覆盖降压、线性稳压、输入防护、USB-C、RS-485、光耦输入、继电器、传感器、指示灯、按键、复位、晶振和分压等，元件值由程序计算。 | `circuit list`、`circuit show`、`circuit add` |
| 硬件知识与计算 | 按主题查器件、拓扑、布局、EMC 与安规、接口、热设计、信号完整性和量产验证。计算占空比、纹波、损耗、效率、降额、电解电容寿命、死区、I²C 上拉和 ADC 源阻抗等。 | `calc`、[硬件知识索引](easyboard/skills/easyboard/references/hardware/index.md) |

</details>

<details>
<summary><strong>电气核对与电源设计</strong></summary>

| 功能 | 实现细节 | 命令 |
| --- | --- | --- |
| 未接引脚核对 | 画图前按实际符号逐脚检查 `nets` 和 `noConnect`。必接脚漏连或脚号不存在时停止，并列出位号和脚号。有意不接的其他引脚用 `noConnect` 声明。 | `build` 的 `floating_pins`、`review --read-symbols` |
| 电源设计 | 生成电源树及电流预算，按输入、负载与热条件对比 LDO 和降压方案。电源主干优先布线，报告最窄处承载电流并按需铺铜。 | `circuit power`、`build` |
| 降额核对 | 用立创参数和规格电压、电流估算应力，覆盖电容、二极管、TVS 钳位电压、MOSFET、保险丝、稳压器、降压电感饱和电流及电阻最坏功耗。依据不足的项目列出原因。 | `lint --parts`、`build` |

</details>

<details>
<summary><strong>构建、改版与交付</strong></summary>

| 功能 | 实现细节 | 命令 |
| --- | --- | --- |
| 硬件闭环 | 规格检查、原理图、引脚与网表核对、仿真、布局、布线、覆铜与过孔、DRC 和发版，每步回读核对。 | `build` |
| 原位修改 | 在指定板上更新原理图与 PCB，支持换料和跨原理图页移动器件。导入 PCB 后按位号和料号核对新件及旧件残留。可独立重布信号线，也可原位重规划板框、排布、覆铜与布线。 | `build --target modify`、`build --target modify --relayout`、`reroute` |
| 发版核对 | 导出 Gerber、BOM、坐标与 IPC 网表。核对必需层、料号及位号、坐标在板框内、过孔压焊盘和 PCB 网络连通性，并列出扩展库及可用的同值同封装基础库替代料。记录 PCB ID、构建和设计规格的对应关系。 | `release`、`build` |
| 复现与自检 | 离线生成排布与布线计划。现有三个回归用例覆盖排布、直连、过孔、铺铜和电源策略。 | `plan`、`selftest`、`golden` |
| Agent 运行与诊断 | 一步一行摘要，报告保存完整记录。支持 Claude Code、Codex、OpenCode 和 DeepSeek Harness，提供客户端连接及会话排查。 | `summary`、`doctor`、`skills install` |

</details>

## 排布与布线规则

### 先确认能装、能插、能操作

| 设计问题 | 排布与复核方法 |
| --- | --- |
| 哪些器件要靠板边？ | 先看插头、开关拨柄和排线从哪里进出。侧出音蜂鸣器对准外壳开孔，顶出音型号可放板内。电池座要留出装卸电池的空间。 |
| 器件间会不会干涉？ | 合并器件本体、封装丝印和焊盘安全框，自动排布时每侧再留 0.25 mm。逐对复核重叠与间距，缺外形时查机械图，另查高度和插拔空间。 |
| 怎样缩小板框？ | 去耦电容靠对应电源脚，稳压器与输入输出电容成组，LED 与限流电阻成组。比较板边组合、关键网络跨度和空白区，再收紧布局。 |
| 哪些位置由模型决定？ | Agent 可指定功能分组、板边和朝向，也可在固定板框中用 `atMm` 明确坐标。其余位置交给规则求解。指定坐标和自动排布都复核装配间距。 |
| 位号放在哪里？ | 位号避开焊盘、过孔和其他器件，放不下的列在摘要里，装配时可对照坐标文件。 |

[器件放置流程](easyboard/skills/easyboard/references/placement-flow.md) · [完整布局规则](easyboard/skills/easyboard/references/layout-rules.md)

### 关键回路分开处理

- **电源和大电流回路**　从入口经过保护、稳压、储能到负载，再追踪回流。稳压器组可旋转朝向入口，入口焊盘预留出线走廊。按支路规划局部铺铜，检查窄颈、过孔和最大同时负载。
- **USB 与高速差分线**　先从接口和芯片脚号确认差分对，按实际叠层规划线宽、线距和参考面。对 USB-C 的两种插向分别追踪到芯片，计入串联器件两侧的走线，复测长度差和换层回流。
- **晶振与禁铺区**　分别检查振荡反馈的两支走线、负载电容和局部地回流。按器件手册在 PCB 上落实护线、禁布或禁铺，逐层复查。测量窗口只负责检查，去孤铜产生的禁铺区也不能代替设计禁区。
- **参考地与过孔**　按叠层保留连续参考地。贴片地就近打孔，按需加缝合孔和散热孔，核对地铜连通性、过孔压焊盘和孤岛处理结果。

EasyBoard 先规划关键回路和可直连的焊盘，其余连接交给编辑器布线引擎。布完后回读实际结果，核对计划直连、未连接项和 DRC。[布线指南](easyboard/skills/easyboard/references/routing-guide.md) · [装配与关键回路复核](easyboard/skills/easyboard/references/physical-review.md)

### 实际铜线验收

布线完成后，从嘉立创 EDA 回读实际铜线，按网络和铜层追踪连续线段。在线宽、间距、连通性和回流满足要求时，优先用直线，**尽量减少转角，用 45° 过渡，禁止直角转弯**。走线形状和 DRC 分别核对。

采用 `chamfer45` 或 `free45` 时，EasyBoard 会检查实际铜线上的同向短台阶。在间距允许且能保留端点、线宽和同网接点时，将短台阶合并为一次 45° 转接，再重铺铜并复查 DRC。`routing.md` 列出待复核的网络、铜层和位置。 [走线形状验收规则](easyboard/skills/easyboard/references/routing-guide.md#走线形状验收)

## 命令示例

以下是按需选用的独立命令。涉及写入的命令请先确认目标规格、工程和板名。

<details>
<summary><strong>查料、生成电路和计算参数</strong></summary>

```sh
easyboard parts --search "Qwiic" "CH340C" --limit 5
easyboard parts C8734 C84681
easyboard pins C84681
easyboard datasheet C8734 --spec spec.json --ref U1
easyboard common R 4.7k
easyboard fab 4
easyboard circuit list
easyboard circuit add spec.json buck vin_net=VIN vout_net=5V vin=24 vout=5 current_ma=1000
easyboard circuit power vin=5 vin_min=4.4 vout=3.3 current_ma=300
easyboard calc buck vin=200 vout=100 iout=10 fsw=100k l=100u rds_hs=20m rds_ls=20m tr=25n tf=15n
```

`parts --search` 调用官方 `lib_Device.search` 逐词查询，合并重复料号后批量获取详情。多关键词直接用这条命令。实验选项 `parts --native-batch` 单独调用 `batchSearchDevices`，在专业版 4.1.126 和 4.1.128 的半离线环境均复现返回格式异常，见[排障记录](easyboard/skills/easyboard/references/recovery.md#器件查询)。

`fab` 查询两层、四层、六层或八层的工艺取值与默认叠层。`calc` 也支持 `derate`、`ecap-life`、`deadtime`、`i2c-pullup` 和 `adc-source`。

</details>

<details>
<summary><strong>验证、复现与发版</strong></summary>

```sh
easyboard lint examples/stm32-ldo/spec.json --parts tests/fixtures/stm32-ldo.parts.json
easyboard sim examples/stm32-ldo/spec.json --parts tests/fixtures/stm32-ldo.parts.json
easyboard plan examples/stm32-ldo/spec.json --footprints tests/fixtures/stm32-ldo.footprints.json
easyboard summary --board stm32-ldo
easyboard review --spec examples/stm32-ldo/spec.json --read-symbols
easyboard review "runs/构建目录" --spec examples/stm32-ldo/spec.json --release "runs/发版目录/release"
easyboard boards --project demo1
easyboard inspect --project demo1 --board stm32-ldo
easyboard inspect --project demo1 --board stm32-ldo --net GND --json
easyboard preview3d --project demo1 --board stm32-ldo --view iso --out pcb_3d.png
easyboard release --project demo1 --board stm32-ldo --spec examples/stm32-ldo/spec.json
easyboard reroute --project demo1 --board stm32-min --spec examples/stm32-min/spec.json --decide agent
```

`parts --json` 可生成降额与仿真使用的器件参数。`build --verbose` 查看每步完整摘要。`reroute` 会修改指定 PCB，先确认工程与板名。

**可选的 RSI 试排**　差分扇出卡住时，模型可指定能动的器件，让 EasyBoard 在同一份封装上自动试几轮。下例允许对 U3、U5 合计尝试 6 个候选，位号按项目替换。

```sh
easyboard plan spec.json --footprints "$run"/steps/*_pcb_prepare.json --explore U3 U5 --rsi 6 --out trials.json
```

每次试排都重新检查布局和差分通道。脚序有进展时继续查走廊，主线排通后再看支线。遇到排布冲突、其他已排通的差分对受阻，相关候选只保留在明细里。完成规划、没有进展或用完次数时停止。模型可以直接设计，也可以用 `--compare` 比较自拟方案。试排只生成建议，实际铜线、回流、原生 DRC 和发版仍需在同版工程上复核。

原理图同步后逐页筛查器件包围盒，疑似重叠和缺少包围盒的位号会出现在评审中。布线后按图元 ID 核对同层覆铜实际顺序，按焊盘网名读取飞线、线宽和网络规则。网络总长包含支线，差分仍按端点复量。原生包围盒检查和 3D 相机需要 4.1.118 或更高版本。

`preview3d` 使用可见的嘉立创窗口。可选 `iso`、`top`、`bottom`，省略 `--out` 保留预览窗口。导出 PNG 后请核实元件模型已加载。

</details>

<details>
<summary><strong>回归、自检与展示</strong></summary>

```sh
easyboard selftest
easyboard golden
easyboard evidence
easyboard showcase "runs/运行目录名" --meta meta.json
```

`selftest` 在不开编辑器的情况下跑测试和规格检查。规则有意变更时用 `golden` 更新已有的回归存档。`evidence` 按示例规格中的工程名和板名查找最近一次通过的设计运行，汇总到 `docs/evidence/<示例目录名>/`。`showcase` 使用指定的运行目录与元数据生成展示页。 [在线展示](https://gjjjjjjjjjy.github.io/easyboard/)

</details>

## 运行结果

在 `runs/<时间>-<工程>/` 查看本次记录。文件按实际执行的阶段生成。

| 文件 | 内容 |
| --- | --- |
| `report.md`、`report.json`、`steps/NN_<步骤>.json` | 步骤状态、输入输出、耗时、失败原因 |
| `handoff.md`、`findings.json` | 交接摘要与已登记问题的复测记录 |
| `netlist.enet` | 从编辑器导出的网表 |
| `schematic.png`（多页时为 `schematic_png/` 下各页）、`pcb_preview.png` | 原理图与器件排布图 |
| `schematic_preview.md`、`pcb_preview.md` | 纯文本模型可读的字符示意图和器件连接摘要 |
| `assembly.json`、`layout-quality.json` | 装配间距、缺失外形、板边排列、空白区和关键网络跨度 |
| `critical-copper.json`、`critical.json` | 回读铜线与关键回路量测。`nativeNetworks` 记录最终实铺优先级、飞线、关键网络铜线和原生规则 |
| `pcb_routed.png`、`routing.md` | 布线图和文字版本，显示各铜层走线（多层板内层分色）、过孔、直连与读回结果 |
| `routing_plan.json`、`pcb_rules.json` | 电源树、直连、线宽及依据、铺铜、过孔与布线参数 |
| `sim/sim.md`、`sim/sim.cir` | 电源仿真结果与 ngspice 网表 |
| `release/` | Gerber、BOM、坐标文件及 IPC 网表。`release.json` 关联 PCB ID、构建和规格。声明差分对时，`impedance.json` 记录生产叠层与几何读回结果。 |

## 项目文档

| 内容 | 文档 |
| --- | --- |
| 架构、编译烧录计划与工程规则 | [设计说明](docs/design.md) |
| 规格结构和约束 | [设计规格格式](easyboard/skills/easyboard/references/spec-format.md) |
| 器件排布、布线、覆铜、过孔和丝印 | [布局与布线规则](easyboard/skills/easyboard/references/layout-rules.md) |
| 独立评审与同版证据 | [设计评审](easyboard/skills/easyboard/references/design-review.md) · [实板装配与铜线](easyboard/skills/easyboard/references/physical-review.md) |
| 立创开发板参考资料 | [项目目录](easyboard/skills/easyboard/references/hardware/lckfb-project-catalog.md) · [参考电路](easyboard/skills/easyboard/references/hardware/lckfb-reference-designs.md) · [多层板案例](easyboard/skills/easyboard/references/hardware/lckfb-multilayer-cases.md) |
| 数据手册解析和引脚核对 | [数据手册解析](docs/datasheet.md) |
| 器件、电源、接口、测量、制造与量产验证 | [硬件知识索引](easyboard/skills/easyboard/references/hardware/index.md) |
| 已验证能力、平台实测及复杂板计划 | [验收标准与记录](docs/acceptance.md) |

后续宿主与评测计划包括 WorkBuddy 适配及独立 DeepSeek API 运行器。独立运行器计划沿用同一套 EasyBoard 工具接口，用于多模型评测。 [路线图](docs/design.md#13-路线图)

## 反馈与许可

**你想让 EasyBoard 画一块什么板子？** 欢迎在 [GitHub Issues](https://github.com/gjjjjjjjjjy/easyboard/issues) 留下一句话需求、分享实测经验，或一起改进选型、布局和布线规则。报告问题时，请附平台、客户端版本、失败步骤和最小复现规格。

EasyBoard 是基于嘉立创 EDA 专业版官方内置 CLI 的第三方社区项目，参加嘉立创 EDA AI 硬件开发工具生态热身赛。项目采用 Apache-2.0 许可，随附 Skill 保留各自许可证。 [项目许可证](LICENSE) · [第三方声明](easyboard/skills/third_party/NOTICE.md)

<p align="center"><a href="#按任务调用">选择任务 ↑</a>　·　<a href="#功能一览">功能一览</a>　·　<a href="#命令示例">命令示例</a>　·　<a href="https://gjjjjjjjjjy.github.io/easyboard/">在线展示 ↗</a></p>
