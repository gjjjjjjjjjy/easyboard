<h1 align="center">EasyBoard：硬件全流程 Agent</h1>

<p align="center"><strong>许愿式做硬件，从说出想要的板子，到编译并烧录固件。</strong></p>

<p align="center">#嘉立创EDA AI生态热身赛 · #嘉立创EDA CLI API AI硬件开发工具生态热身赛</p>

![EasyBoard Agent 正在对照原理图布置并检查 PCB](docs/assets/easyboard-agent-cover.webp)

<p align="center">
  <a href="#工作流程">工作流程</a> ·
  <a href="#功能一览">功能一览</a> ·
  <a href="#快速上手">快速上手</a> ·
  <a href="#命令示例">命令示例</a> ·
  <a href="https://gjjjjjjjjjy.github.io/easyboard">在线展示</a>
</p>

说出你想要的板子，EasyBoard Agent 制定方案、核对立创器件、写设计规格，通过**嘉立创 EDA 专业版**完成原理图、电源仿真和 PCB 布局布线，并导出与核对制造文件。每个硬件阶段的核对结果交回 Agent，供它定位问题、修改方案和重跑。

**当前进度**　硬件设计与发版闭环已经实跑验证。**软件编写、固件编译与烧录处于开发中**。计划根据硬件引脚和接口编写软件，接入本地编译、目标板烧录和相关错误的自动调试。

当前面向以 MCU 为核心的中小型板卡，包括控制板、传感器与采集板、USB 转接与调试工具、电源模块和物联网节点。板卡规格支持双层、四层、六层与八层，多层板的信号层、参考地、内层载流与制造文件按铜层核对。 [多层板硬件资料](easyboard/skills/easyboard/references/hardware/multilayer.md) · [多层板设计](docs/design.md#多层板设计) · [路线图](docs/design.md#13-路线图)

## 工作流程

```mermaid
flowchart LR
    A["自然语言需求"] --> B["主 Agent · 方案、选型与规格"]
    B --> P["独立电气预审"]
    P -->|确认缺陷| B
    P --> C["EasyBoard CLI · 构建、回读与导出"]
    C --> E["独立子 Agent · 电气、PCB、验证"]
    C -->|构建失败| B
    E -->|确认缺陷| B
    E --> F["交付结果与待核事项"]
    F -.-> D["软件编写、编译与烧录（开发中）"]
```

| 阶段 | Agent 做什么 | 程序执行和核对什么 |
| --- | --- | --- |
| 需求与方案 | 拆解功能、供电、接口和尺寸，追问会影响方案的条件。 | 查找客户端、运行模式和工程目录。 |
| 选型与规格 | 根据输入范围、电流、散热和封装定方案，把立创料号、引脚、网络和功能块写进 `spec.json`。 | 核对料号、封装及基础库归属，按电路模板算元件值，检查悬空网络、电流预算和引脚名。 |
| 原理图与仿真 | 根据网表、数据手册和仿真结果复核方案。 | 按功能块绘图，回读网表逐脚校验。用 ngspice 检查电压、压差余量、功耗、LED 电流等，另做器件降额核对。 |
| PCB 与发版 | 根据报告调整功能分组、连接器朝向和机械约束。 | 规则排布、电源主干先布、直连、铺铜和过孔，回读连通性及 DRC，导出并核对制造文件。 |
| 独立评审 | 新板和电气改版先做独立预审。构建后，主 Agent 按改动派遣电气、PCB 和验证角色，根据确认的缺陷修订设计并重跑。 | `easyboard review` 整理规格、符号和同一版次的网表、PCB 读回及发版来源，供各角色按用户需求查证。 |
| 软件与固件 · 开发中 | 根据硬件规格编写应用逻辑，按编译和烧录报告定位问题。 | 计划从回读网表生成引脚配置、时钟和外设初始化，接入本地编译和目标板烧录。 |
| 自动调试 | 读失败摘要，修正规格或方案后重跑。 | 写入各步骤的输入输出、失败原因和位置，保留文字版与图形版检查资料。硬件阶段已接入。 |

模型的方案质量会体现在规格里。对同一份规格、封装数据和运行参数，`easyboard plan` 可复现规则排布与布线计划。Agent 可使用简短的文本摘要核对结果，也可查看原理图和 PCB 预览。 [设计说明](docs/design.md) · [多 Agent 工作流](docs/design.md#22-多-agent-工作流)

## 功能一览

| 功能 | 实现细节 | 命令 |
| --- | --- | --- |
| 硬件闭环 | 规格检查、原理图、引脚与网表核对、仿真、布局、布线、覆铜与过孔、DRC 和发版，每步回读核对。 | `build` |
| 立创选型 | 按关键词查候选，按 C 编号核对型号、符号、封装和基础库 / 扩展库，筛除社区伪编号。 | `parts --search`、`parts`、`pins` |
| 数据手册 | 下载 PDF 后在本地提取引脚编号、名称、类型和可识别的复用功能，与编辑器符号比对，支持写入规格 `pinNames`。摘要标出待人工核对的引脚。 | `datasheet` |
| 未接引脚核对 | 画图前按实际符号逐脚检查 `nets` 和 `noConnect`。必接脚漏连或脚号不存在时停止，并列出位号和脚号。有意不接的其他引脚用 `noConnect` 声明。 | `build` 的 `floating_pins`、`review --read-symbols` |
| 常用器件表 | 收录 1,014 个已从器件库核对的常用器件，基础库优先。包括 E24 电阻、常用电容、二极管、TVS、MOSFET、晶振、磁珠、保险丝、连接器、运放和接口芯片，并提供可用的符号脚序。 | `common` |
| 电路模板 | 16 个模板覆盖降压、线性稳压、输入防护、USB-C、RS-485、光耦输入、继电器、传感器、指示灯、按键、复位、晶振和分压等，元件值由程序计算。 | `circuit list`、`circuit show`、`circuit add` |
| 电源设计 | 生成电源树及电流预算，按输入、负载与热条件对比 LDO 和降压方案。电源主干优先布线，报告最窄处承载电流并按需铺铜。 | `circuit power`、`build` |
| 硬件知识与计算 | 按主题查器件、拓扑、布局、EMC 与安规、接口、热设计、信号完整性和量产验证。计算占空比、纹波、损耗、效率、降额、电解电容寿命、死区、I²C 上拉和 ADC 源阻抗等。 | `calc`、[硬件知识索引](easyboard/skills/easyboard/references/hardware/index.md) |
| 降额核对 | 用立创参数和规格电压、电流估算应力，覆盖电容、二极管、TVS 钳位电压、MOSFET、保险丝、稳压器、降压电感饱和电流及电阻最坏功耗。依据不足的项目列出原因。 | `lint --parts`、`build` |
| 发版核对 | 导出 Gerber、BOM、坐标与 IPC 网表。核对必需层、料号及位号、坐标在板框内、过孔压焊盘和 PCB 网络连通性，并列出扩展库及可用的同值同封装基础库替代料。记录 PCB ID、构建和设计规格的对应关系。 | `release`、`build` |
| 原位修改 | 在指定板上更新原理图与 PCB，支持换料和跨原理图页移动器件。导入 PCB 后按位号和料号核对新件及旧件残留。可独立重布信号线，也可原位重规划板框、排布、覆铜与布线。 | `build --target modify`、`build --target modify --relayout`、`reroute` |
| 复现与自检 | 离线生成排布与布线计划。现有三个回归用例覆盖排布、直连、过孔、铺铜和电源策略。 | `plan`、`selftest`、`golden` |
| Agent 运行与诊断 | 一步一行摘要，报告保存完整记录。支持 Claude Code、Codex、OpenCode 和 DeepSeek Harness，提供客户端连接及会话排查。 | `summary`、`doctor`、`skills install` |

## 快速上手

### 1. 环境与安装

需要 **Python 3.10+** 和 **嘉立创 EDA 专业版桌面客户端 4.1.70+**。启动编辑器并使用半离线模式，工程写入本机，器件库在线查询。安装 ngspice 后可启用电源仿真。 [嘉立创 EDA 专业版下载](https://lceda.cn/page/download)

| 平台 | 实测情况 |
| --- | --- |
| macOS | 嘉立创 EDA 专业版 4.1.126 半离线模式完成硬件闭环。 |
| Linux | 完成客户端定位、XDG 文档目录和连接验证。4.1.123 的半离线运行记录为 22/23 步，末步工程清单核对需要在工程所在机器完成。 |
| Windows | 已实现客户端和文档目录查找、UTF-8 控制台及 ngspice 控制台版适配，待完整实机闭环。 |

#### macOS 安装

```sh
git clone https://github.com/gjjjjjjjjjy/easyboard.git
cd easyboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[preview]"
easyboard doctor
```

#### Windows 独立安装

安装 Git 和 Python 3.10+，打开 Windows 版嘉立创 EDA 专业版并切到半离线。以下命令在 PowerShell 执行。

```powershell
git clone https://github.com/gjjjjjjjjjy/easyboard.git
Set-Location easyboard
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[preview]"
$env:Path = (Resolve-Path .\.venv\Scripts).Path + [IO.Path]::PathSeparator + $env:Path
easyboard.exe lint examples/stm32-min/spec.json
easyboard.exe doctor
```

使用 DeepSeek Harness 时，安装 Node.js 24.9+，在同一个 PowerShell 窗口执行下面两条命令。进入会话后输入 `/easyboard` 加一句画板需求。 [DeepSeek Harness 官方启动说明](https://github.com/deepseek-ai/deepseek-harness#run-from-npm)

```powershell
easyboard.exe skills install --host dsh
npx.cmd @deepseek-ai/dsh web
```

#### Linux 独立安装

安装 Git 和带 `venv` 的 Python 3.10+。Debian 或 Ubuntu 缺少 `venv` 时安装 `python3-venv`。打开对应架构的 Linux 版嘉立创 EDA 专业版并切到半离线。

```bash
git clone https://github.com/gjjjjjjjjjy/easyboard.git
cd easyboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[preview]"
easyboard lint examples/stm32-min/spec.json
easyboard doctor
```

使用 DeepSeek Harness 时，安装 Node.js 24.9+，在已激活 EasyBoard 环境的终端执行下面两条命令。进入会话后输入 `/easyboard` 加一句画板需求。 [DeepSeek Harness 官方启动说明](https://github.com/deepseek-ai/deepseek-harness#run-from-npm)

```bash
easyboard skills install --host dsh
npx @deepseek-ai/dsh web
```

`pdfplumber` 随安装用于本地读取数据手册。`[preview]` 安装 matplotlib 以生成预览图。需要从任意目录执行时，可以在仓库根目录用 `pipx install -e ".[preview]"` 或 `uv tool install -e ".[preview]"` 安装到独立的工具环境。

### 2. 装入 Agent 宿主

```sh
easyboard skills install --host all
```

`all` 安装到 Claude Code、Codex 和 DeepSeek Harness 的 Skill 目录。OpenCode 读取 Claude Code 与 Codex 的目录，也可使用 `--host opencode` 单独安装。`--scope project` 安装到项目的宿主目录。EasyBoard 随包附带嘉立创官方的 `easyeda-cli` 和 `easyeda-schematic-review`。 [第三方 Skill 声明](easyboard/skills/third_party/NOTICE.md)

使用 **DeepSeek Harness** 时，可直接安装到其原生 Skill 目录。

```sh
easyboard skills install --host dsh
```

用户级目录为 `~/.dsh/skills`。设置 `DSH_HOME` 时使用其下的 `skills`。加 `--scope project` 时使用项目的 `.dsh/skills`。在已能运行 `easyboard` 的环境中启动 `dsh`，在会话里输入 `/easyboard` 加一句画板需求，也可以直接描述需求让宿主自动选择 Skill。 [DeepSeek Harness Skill 发现规则](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.zh.md#根目录与优先级)

### 按任务调用

| 要做什么 | DeepSeek Harness 示例 | CLI 参数 |
| --- | --- | --- |
| 设计整板 | `/easyboard 设计一块 USB-C 供电的温湿度采集板` | `--stage board`（默认） |
| 仅原理图 | `/easyboard-schematic 画温湿度采集电路，保留下载接口` | `--stage schematic` |
| 仅布局 | `/easyboard-layout 按 spec.json 放置器件，接口朝板外` | `--stage layout` |
| 仅布线 | `/easyboard-route 保留现有布局，完成布线和回流检查` | `--stage route` |

在 Codex 中把入口前的 `/` 换成 `$`。直接运行示例为 `easyboard build spec.json --stage layout --decide agent`。已有工程用 `project.name` 和 `project.board` 定位原板。布局和布线都读取同版规格与现有原理图。重排已有 PCB 需明确授权 `--relayout` 清除旧板框和铜线。单独布线保留器件坐标，重建铺铜与信号走线。单阶段完成后停在本阶段，不自动导出下单包。

四个入口每轮都做电气预审和产物复审。`easyboard review` 整理同版证据，电气角色独立核对需求、引脚和负载，再按任务追加 PCB、验证角色。缺少子 Agent 工具时逐项自查，标为「待独立评审」。 [独立设计评审](easyboard/skills/easyboard/references/design-review.md)

> 请设计一块 5 V 供电的双层传感器板，预留 I²C 和调试接口，优先用立创基础库器件。确认会影响选型与尺寸的条件后，完成设计、检查和发版。

### 3. 从规格运行

有设计规格时，在仓库根目录运行以下命令。也可以先使用仓库内的回归用规格验证环境。 [设计规格格式](easyboard/skills/easyboard/references/spec-format.md)

```sh
easyboard lint examples/stm32-min/spec.json
easyboard build examples/stm32-min/spec.json --decide agent
```

| 参数 | 选项 | `--decide agent` 的默认行为 |
| --- | --- | --- |
| `--target` | `new-project` 新建工程、`new-board` 在已有工程中新建板子、`modify` 原位修改 | 按工程是否存在选择新建工程或新建板子 |
| `--route-style` | `chamfer45`、`orthogonal`、`free45`、`free90` | `chamfer45` |
| `--signal-width` | 信号线宽，单位 mil，最小 8 | 规格中的线宽，缺省 8 mil |

希望逐项选择时用 `--decide user`。Agent 重跑本次新建的板时，将 `project.board` 对准摘要中的实际板名，再用 `--target modify`。需要重新排布 PCB 时加 `--relayout`。 [运行参数与原位修改](docs/design.md#3-与用户的交互约定)

<details>
<summary>客户端环境、ngspice 与排查方法</summary>

macOS 可用 `brew install ngspice`。Linux 可使用 `sudo apt install ngspice`、`sudo dnf install ngspice` 或 `sudo pacman -S ngspice`，按发行版选择。Windows 安装后将 `ngspice_con.exe` 所在目录加入 PATH，也可设置 `EASYBOARD_NGSPICE`。 [ngspice 下载](https://ngspice.sourceforge.io/download.html)

| 环境变量 | 指定内容 |
| --- | --- |
| `EASYBOARD_CLI` | 编辑器可执行文件。macOS 常见路径为 `/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro`，Windows 常见路径为 `C:\Program Files\lceda-pro\lceda-pro.exe`，Linux 支持 PATH、桌面入口及常见安装目录。 |
| `EASYBOARD_PROJECT_ROOT` | 工程目录。默认读取编辑器 `config.json` 中的 `APP_PROJECT_DIR`。Linux 按 XDG 文档目录解析，中文系统常见 `~/文档`。 |
| `EASYBOARD_NGSPICE` | ngspice 可执行文件路径。Windows 使用控制台版 `ngspice_con.exe`。 |

| 现象 | 排查和处理 |
| --- | --- |
| macOS 提示 `LCEDA-Pro/logs` 写权限不足或 `EPERM` | 给运行 Agent 的宿主打开「隐私与安全性 → 文件与文件夹 → 文稿」访问权限，再重启宿主。 |
| `ENV_BLOCKED` | 用 `easyboard doctor` 确认缺少的工程目录访问或本地客户端连接权限，按宿主的授权方式放行对应操作。 |
| 查到的器件符号或封装异常 | 用 `doctor` 检查运行模式。全离线使用本地器件库。网络可用时用 `doctor --fix` 切到半离线。 |
| 客户端进程还在，窗口打不开 | 用 `easyboard window` 新开窗口，或用 `doctor --fix` 检查与启动。客户端卡住时可用 `doctor --restart`，它要求没有用户打开的窗口。 |
| Agent 找不到命令或 Skill | 激活虚拟环境，或在仓库中用 `python3 -m easyboard`。确认 `skills install --host` 对应实际宿主。 |
| 命令被中途终止 | 检查宿主的命令超时。按布线规模为 `build` 留出运行时间。 |
| `PROJECT_BUSY`、`notLoaded`、要求激活图页 | 查看是否有其他任务正在同一工程运行，或有用户窗口打开同一 PCB。当前任务结束并关闭相应图页后，再用 `doctor --fix` 检查残留会话。只读检查 PCB 用 `easyboard inspect`。 |
| `SESSION_CLOSED` | 检查同一运行是否被其他客户端操作关闭，按摘要确认状态后重跑。同一工程的运行按顺序执行。 |

</details>

## 排布与布线规则

1. **功能器件成组。** 去耦电容靠电源引脚，限流电阻与 LED、上下拉电阻与信号脚、输入输出电容与稳压器各自成组。自动板框会比较连接器板边组合，再在间距合规的条件下收紧布局。
2. **电源从入口开始。** 电源入口、保护或输入电容、稳压器、输出电容和负载形成电源链。稳压器组可旋转以使输入朝入口。为入口焊盘保留出线走廊，按电流预算布电源主干，按散热、电流和规格决定电源铺铜。
3. **能直连的先直连。** 相关焊盘尽量对齐，用直线或 45° 拐角完成固定布线。其余连接交给编辑器布线引擎，读回核对计划直连、未连接项和 DRC。
4. **地与过孔一起核对。** 底层设置接地平面，贴片地就近打过孔，按规则加缝合和散热过孔。核对顶层地铜接地和过孔压焊盘，记录孤岛处理结果。
5. **位号按制造要求排版。** 位号避让焊盘、过孔和其他器件，放不下的位号列在摘要里，装配使用坐标文件。

程序用相同的间距规则做排布与读回核对。`atMm` 用于固定板框下的机械约束，例如安装孔、按键和接口。 [完整布局规则](easyboard/skills/easyboard/references/layout-rules.md) · [布线指南](easyboard/skills/easyboard/references/routing-guide.md)

### 实际铜线验收

布线完成后，从嘉立创 EDA 回读实际铜线，按网络和铜层追踪连续线段。在线宽、间距、连通性和回流满足要求时，优先用直线，尽量减少转角。连续铜线用 **45° 过渡，禁止直接折成 90°**。走线形状和 DRC 分别核对。

采用 `chamfer45` 或 `free45` 时，EasyBoard 会检查实际铜线上的同向短台阶。在间距允许且能保留端点、线宽和同网接点时，将短台阶合并为一次 45° 转接，再重铺铜并复查 DRC。`routing.md` 列出待复核的网络、铜层和位置。 [走线形状验收规则](easyboard/skills/easyboard/references/routing-guide.md#走线形状验收)

## 命令示例

### 查料、生成电路和计算参数

```sh
easyboard parts --search "Qwiic"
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

`fab` 查询两层、四层、六层或八层的工艺取值与默认叠层。`calc` 也支持 `derate`、`ecap-life`、`deadtime`、`i2c-pullup` 和 `adc-source`。

### 验证、复现与发版

```sh
easyboard lint examples/stm32-ldo/spec.json --parts tests/fixtures/stm32-ldo.parts.json
easyboard sim examples/stm32-ldo/spec.json --parts tests/fixtures/stm32-ldo.parts.json
easyboard plan examples/stm32-ldo/spec.json --footprints tests/fixtures/stm32-ldo.footprints.json
easyboard summary --board stm32-ldo
easyboard review --spec examples/stm32-ldo/spec.json --read-symbols
easyboard review "runs/构建目录" --spec examples/stm32-ldo/spec.json --release "runs/发版目录/release"
easyboard boards --project demo1
easyboard inspect --project demo1 --board stm32-ldo
easyboard release --project demo1 --board stm32-ldo --spec examples/stm32-ldo/spec.json
easyboard reroute --project demo1 --board stm32-min --spec examples/stm32-min/spec.json --decide agent
```

`parts --json` 可生成降额与仿真使用的器件参数。`build --verbose` 查看每步完整摘要。`reroute` 会修改指定 PCB，先确认工程与板名。

### 回归、自检与展示

```sh
easyboard selftest
easyboard golden
easyboard evidence
easyboard showcase "runs/运行目录名" --meta meta.json
```

`selftest` 在不开编辑器的情况下跑测试和规格检查。规则有意变更时用 `golden` 更新已有的回归存档。`evidence` 按示例规格中的工程名和板名查找最近一次通过的设计运行，汇总到 `docs/evidence/<示例目录名>/`。`showcase` 使用指定的运行目录与元数据生成展示页。 [在线展示](https://gjjjjjjjjjy.github.io/easyboard/)

## 运行结果

每次运行在 `runs/<时间>-<工程>/` 留下可逐步核对的记录。

| 文件 | 内容 |
| --- | --- |
| `report.md`、`report.json`、`steps/NN_<步骤>.json` | 步骤状态、输入输出、耗时、失败原因 |
| `netlist.enet` | 从编辑器导出的网表 |
| `schematic.png`（多页时为 `schematic_png/` 下各页）、`pcb_preview.png` | 原理图与器件排布图 |
| `schematic_preview.md`、`pcb_preview.md` | 纯文本模型可读的字符示意图和器件连接摘要 |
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
| 数据手册解析和引脚核对 | [数据手册解析](docs/datasheet.md) |
| 器件、电源、接口、测量、制造与量产验证 | [硬件知识索引](easyboard/skills/easyboard/references/hardware/index.md) |
| 已验证能力、平台实测及复杂板计划 | [验收标准与记录](docs/acceptance.md) |

后续宿主与评测计划包括 WorkBuddy 适配及独立 DeepSeek API 运行器。独立运行器计划沿用同一套 EasyBoard 工具接口，用于多模型评测。 [路线图](docs/design.md#13-路线图)

## 反馈与许可

欢迎分享想做的板卡、复现问题和改进建议。报告问题时可附平台、客户端版本、失败步骤和最小复现规格。 [GitHub Issues](https://github.com/gjjjjjjjjjy/easyboard/issues)

EasyBoard 是基于嘉立创 EDA 专业版官方内置 CLI 的第三方社区项目，参加嘉立创 EDA AI 硬件开发工具生态热身赛。项目采用 Apache-2.0 许可，随附 Skill 保留各自许可证。 [项目许可证](LICENSE) · [第三方声明](easyboard/skills/third_party/NOTICE.md)
