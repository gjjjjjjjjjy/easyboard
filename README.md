# EasyBoard：硬件全流程 Agent

#嘉立创EDA AI生态热身赛 #嘉立创EDA CLI API AI硬件开发工具生态热身赛

在线展示：https://gjjjjjjjjjy.github.io/easyboard

易板。**许愿式做硬件**：说出想要什么板子，Agent 完成方案、选型、原理图、仿真、PCB 与程序；每一步回读核对、出错自动调试，形成闭环——
发现问题自己定位、修改、重跑，直到全部通过，交给你一个可以下单的工程和可以编译的程序。

适用于以 MCU 为核心的中小型板卡：控制板、传感器与采集板、USB 转接与调试工具、电源模块、物联网节点等；
高速设计（DDR、射频、高速差分）后续逐步扩展。第三方社区项目，只使用嘉立创 EDA 专业版内置的官方 CLI，非嘉立创官方产品。

## 功能一览

| 功能 | 做什么 | 命令 |
| --- | --- | --- |
| 一键闭环 | 从设计规格到可下单的 PCB：规格检查 → 原理图 → 网表核对 → 读手册核对引脚 → 电源仿真 → 排布 → 布线 → 铺铜与过孔 → DRC，每步回读核对 | `easyboard build` |
| 选型核对 | 按立创编号核对型号、封装、基础库 / 扩展库；搜索时过滤社区伪编号 | `easyboard parts` |
| 读数据手册 | 下载立创手册并在本地解析引脚表（编号、名称、类型、复用功能），与编辑器符号比对，可写入规格 | `easyboard datasheet` |
| 常用器件表 | 1000 个已在嘉立创器件库核对过的通用器件（E24 电阻 4 种封装、常用电容、二极管、TVS / ESD、MOS、三极管、晶振、磁珠、保险丝、连接器、运放、接口芯片），基础库优先，附符号脚序；电路模板的阻容编号由它给出 | `easyboard common` |
| 电路库 | 16 个常用电路模板（降压、线性稳压、输入防护、USB-C、RS-485、光耦输入、继电器、传感器、指示灯、按键、复位、晶振、分压等），元件值由程序计算 | `easyboard circuit` |
| 电源设计 | 电源树与电流预算；在低压差稳压器与降压芯片中选型并给出理由；电源主干先布、报告最窄处承载电流；按需铺铜 | `easyboard circuit power`、`build` |
| 硬件知识与计算 | 电源变换、器件降额、布局与测量、EMC 与安规、量产验证、MCU / 物联网小板、现场接口、电机驱动、模拟前端、电池、读数据手册、热设计、可制造性、信号完整性（121 条，每条标注依据，另有 60 余条易错说法速查）；占空比、纹波、损耗、效率、降额、电解寿命、死区、I²C 上拉、ADC 源阻抗由固定程序计算 | `easyboard calc`、Skill 的 `references/hardware/` |
| 器件降额核对 | 立创参数 + 规格里的电压 / 电流：电容耐压、二极管、TVS（含钳位电压）、MOSFET、保险丝、稳压器、降压电感饱和电流；查不到应力的列为跳过并说明 | `easyboard lint --parts`、`build` |
| 发版核对 | 导出 Gerber / BOM / 坐标文件 / IPC 网表并核对：层齐全、BOM 与规格一致（防空编号与「型号.1」）、坐标在板框内、扩展库种类与同值同封装的基础库替代、过孔压焊盘、PCB 网表与规格一致；下单文件写到运行目录 `release/` | `easyboard release`、`build` 最后一步 |
| 原理图 | 按功能块分区自动绘制，导出网表逐脚核对 | `build` |
| 电源仿真 | ngspice 核对电源电压、压差余量、功耗、LED 电流、器件降额，模型由器件参数生成 | `easyboard sim` |
| PCB | 规则排布（不用编辑器自动布局）；相关器件对齐直连，不行才走 45° 拐角；地平面、缝合过孔、散热过孔；DRC 为 0 | `build`、`plan` |
| 可复现 | 规格相同则结果相同，换模型也一样；离线算出排布与布线计划；回归存档锁定结果 | `easyboard plan`、`selftest`、`golden` |
| 原位修改 | 在已有板子上更新原理图与 PCB，支持多页原理图（器件可跨页移动），不新建工程、不删其他内容 | `build --target modify`、`reroute` |
| 省 token | 每步一条命令、几行输出；失败时摘要直接给出原因与位置 | `easyboard summary` |
| 自动排查 | 客户端打不开、没有窗口、连不上时逐项检查并自动修复 | `easyboard doctor --fix` |
| 多宿主 | 一条命令装入 Claude Code、Codex、OpenCode；macOS、Windows 与 Linux | `easyboard skills install` |
| 程序（开发中） | 由网表生成引脚配置、时钟与驱动并本地编译，编译错误进入自动调试 | — |

## 它怎么工作

| 阶段 | Agent 做什么 | 程序保证什么 | 状态 |
| --- | --- | --- | --- |
| 许愿 → 方案 | 拆需求：功能、供电、接口、尺寸；只追问会改变方案的参数 | — | ✅ |
| 选型 | 定器件；电源按输入范围、电流、散热在低压差稳压器与降压芯片中选 | 料号、封装、基础库逐个核对；电源选型给出每个候选的理由 | ✅ |
| 写规格 | 器件、网络、功能块；常用电路用模板（元件值由程序计算） | 规格检查：悬空网络、缺电流、引脚名、电流预算 | ✅ |
| 原理图 | — | 按功能块分区绘制，回读网表逐脚核对 | ✅ |
| 仿真 | — | ngspice：电源电压、压差余量、功耗、LED 电流、器件降额 | ✅ |
| PCB | — | 规则排布、电源主干先布、直连布线、地平面与过孔、DRC 为 0 | ✅ |
| 程序 | 按需求写应用逻辑 | 由回读网表生成引脚配置、时钟与驱动，本地编译 | 开发中 |
| 自动调试 | 读每一步的摘要，定位问题，改规格或程序后重跑 | 每步给出失败原因与关键细节；同样的输入得到同样的结果 | 硬件部分 ✅ |

#嘉立创EDA AI生态热身赛

在线展示：<https://gjjjjjjjjjy.github.io/easyboard/>（Demo 1：DeepSeek-V4.1-Flash 驱动完成的两层板，DRC 0；页面由 `easyboard showcase` 从运行记录生成）。

设计说明与规则见 [docs/design.md](docs/design.md)，读数据手册的方案见 [docs/datasheet.md](docs/datasheet.md)，目标验收表、真实工程验证计划与测试用例见 [docs/acceptance.md](docs/acceptance.md)。

## 环境

支持 macOS、Windows 与 Linux（macOS 上完整实测；Linux 已做客户端查找、XDG 文档目录、doctor 连接核对与半离线示例板闭环（EDA 4.1.123，22/23 步通过，末步读本地工程清单需在本机跑））。

- 嘉立创 EDA 专业版桌面客户端 4.1.70 以上（已在 4.1.126 验证），保持打开
- Python 3.10 以上（依赖随安装自动装好）
- 可选：ngspice（电源网络仿真）。macOS：`brew install ngspice`；Linux：`sudo pacman -S ngspice` / `sudo apt install ngspice` /
  `sudo dnf install ngspice`；Windows：从 [ngspice 官网](https://ngspice.sourceforge.io/download.html) 下载，
  解压后把 `bin\ngspice_con.exe` 所在目录加入 PATH，或设置 `EASYBOARD_NGSPICE`

```sh
python3 -m venv .venv                        # Windows：py -m venv .venv
.venv/bin/pip install -e ".[preview]"        # Windows：.venv\Scripts\pip install -e ".[preview]"
.venv/bin/easyboard doctor                   # 排查客户端、连接、窗口、工程目录；有问题加 --fix 自动修复
.venv/bin/easyboard selftest                 # 不开编辑器的自检
```

依赖随安装自动装好：读数据手册用的 pdfplumber 是必装项（Agent 自带功能），预览图用的 matplotlib 在 `[preview]` 里。
想在任意目录直接用 `easyboard` 命令，可用 `pipx install -e .` 或 `uv tool install -e .` 安装。

自动查找失败时可用环境变量指定：

| 变量 | 作用 |
| --- | --- |
| `EASYBOARD_CLI` | 客户端可执行文件（macOS：`/Applications/嘉立创EDA(专业版).app/Contents/MacOS/LCEDA-Pro`；Windows：`C:\Program Files\lceda-pro\lceda-pro.exe`；Linux：`/usr/bin/lceda-pro`、`/opt/apps/lceda-pro/lceda-pro` 等，自动查找先看 PATH 与桌面入口） |
| `EASYBOARD_PROJECT_ROOT` | 工程目录（默认读「文档/LCEDA-Pro/config.json」的 `APP_PROJECT_DIR`；Linux 的「文档」按 XDG user-dirs 解析，中文系统常为 `~/文档`） |
| `EASYBOARD_NGSPICE` | ngspice 可执行文件（Windows 用 `ngspice_con.exe`） |

### 在其他 Agent（Codex、OpenCode 等）里用不了时

嘉立创打不开、没有窗口、连不上时，运行 `easyboard doctor`：它逐项检查客户端、环境、连接、窗口、工程目录与运行模式，`--fix` 自动启动客户端或新开窗口，`--restart` 在客户端卡住时正常停止并重启（有用户窗口时不执行）。其他 Agent 里常见的原因：

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 客户端弹「文件权限不足 … LCEDA-Pro/logs … EPERM」 | macOS 隐私保护：运行 Agent 的应用没有「文稿」权限，它启动的编辑器 CLI 写不了日志 | 系统设置 → 隐私与安全性 → 文件与文件夹（或完全磁盘访问权限），给该应用打开「文稿」，重启该应用 |
| `ENV_BLOCKED … 沙箱` | Agent 在沙箱中执行命令（如 Codex 默认），不能写客户端数据目录、不能连接编辑器 | 让命令在沙箱外运行；或在 Codex 的 config.toml `[sandbox_workspace_write]` 加 `writable_roots = ["~/Documents/LCEDA-Pro"]`（Linux 中文系统为 `~/文档/LCEDA-Pro`）与 `network_access = true` |
| 原理图符号、封装很多不对；命令行总是半离线，进不了在线模式 | 运行模式：命令行只用半离线或全离线（在线模式工程在云端，命令行不能切入）。全离线用本地离线器件库，可能过旧或不全；客户端启动时若没连上网络，会从半离线回落到全离线 | `easyboard doctor` 会指出是哪种；`--fix` 切到半离线（器件库在线查询，立即生效）。启动前确认网络可用 |
| 找不到 `easyboard` 命令 | 没有安装 | 在仓库里 `pip install -e .`，或在仓库目录用 `python3 -m easyboard` |
| Agent 看不到 Skill | 没有装到该宿主 | `easyboard skills install --host codex`（或 `opencode`、`all`） |
| 命令被中途终止 | 宿主的命令超时太短（`build` 需要 30–60 秒） | 调大该宿主的命令超时 |
| 客户端在跑却没有窗口，点程序坞图标没反应 | 嘉立创是单实例应用，窗口全关后进程仍在后台（命令行服务还活着），点图标只激活进程、不新建窗口 | `easyboard window` 新开窗口；或 `easyboard doctor --fix` |
| 用编辑器命令行 `open --path` 看过工程之后，运行报 `PROJECT_BUSY`（来源不明）或「PCB 未能加载」 | 直接用命令行打开工程留下的无头会话没有登记，不会自动关闭，一直占着工程 | 看 PCB 用 `easyboard inspect`（用完即关）；已经留下的确认没人在用后 `easyboard doctor --fix` 关闭 |
| 运行中途报 `SESSION_CLOSED` | 会话被外部关掉，通常是另一个程序用编辑器命令行 `session close` 清理会话时把正在跑的运行一起关了 | 同一工程同一时间只跑一个运行；清理会话只用 `easyboard doctor --fix`（只关运行已结束的遗留会话），不要直接 `session close`；等别的运行结束后重跑 |
| 「PCB 文档未能加载（notLoaded）」「获取所有器件失败，请先激活图页」或 `PROJECT_BUSY` | 同一工程被另一个会话占着：上一次失败或被终止的运行留下的无头会话、另一个仍在跑的运行，或编辑器窗口里开着这块 PCB | 本程序留下的遗留会话会在下次运行前自动关闭；另一个运行在用就等它结束；提示来源不明时确认没有别的程序在用，再运行 `easyboard doctor --fix`；编辑器窗口里开着的 PCB 标签页先关掉 |

## 作为 Agent Skill 使用

```sh
easyboard skills install --host all            # Claude Code（~/.claude/skills）与 Codex（~/.agents/skills）；OpenCode 也会读取
easyboard skills install --host opencode       # 只装到 OpenCode（~/.config/opencode/skills）
easyboard skills install --scope project       # 装进当前仓库（.claude/skills）
```

同时安装本项目 Skill `easyboard` 与官方 Skill `easyeda-cli`、`easyeda-schematic-review`（见 `easyboard/skills/third_party/NOTICE.md`）。

计划扩展：WorkBuddy；以及不依赖 Agent 宿主、直接调用 DeepSeek API 的独立运行器（`easyboard agent`，也用于多模型评测）。

## 命令

每个命令只打印几行结果，完整内容在运行目录，便于 Agent 少读、少写。

```sh
easyboard parts C8734 C84681                   # 核对料号：每个一行（型号、封装、基础 / 扩展库）
easyboard pins C84681                          # 查符号引脚号与引脚名
easyboard datasheet C8734 --spec spec.json --ref U1   # 读数据手册引脚表（本地解析），与符号比对，把用到的引脚名写入规格
easyboard common R 4.7k                        # 常用器件表：已核对的编号，基础库在前（common 不带参数列出类别）
easyboard fab 4                                # 嘉立创工艺取值：两层 / 四层 / 六层的 DRC 规则、加工能力、默认叠层
easyboard circuit list                         # 电路库：16 个常用电路模板
easyboard circuit add spec.json buck vin_net=VIN vout_net=5V vin=24 vout=5 current_ma=1000   # 计算元件值并写入规格
easyboard circuit power vin=5 vin_min=4.4 vout=3.3 current_ma=300   # 电源选型：低压差稳压器还是降压
easyboard calc buck vin=200 vout=100 iout=10 fsw=100k l=100u rds_hs=20m rds_ls=20m tr=25n tf=15n   # 硬件计算：占空比、纹波、损耗、效率（另有 derate、ecap-life、deadtime）
easyboard lint examples/stm32-ldo/spec.json    # 检查规格缺漏
easyboard lint examples/stm32-ldo/spec.json --parts tests/fixtures/stm32-ldo.parts.json   # 同时做器件降额核对（parts.json 由 easyboard parts --json C… 生成）
easyboard sim examples/stm32-ldo/spec.json --parts tests/fixtures/stm32-ldo.parts.json   # 电源网络仿真（ngspice）
easyboard build examples/stm32-min/spec.json --decide agent      # 跑闭环：每步一行，最后十几行摘要
easyboard summary --board stm32-ldo            # 再看某块板最近一次运行的摘要（失败时列出关键细节）
easyboard boards --project demo1               # 列出工程里的板子
easyboard inspect --project demo1 --board stm32-ldo              # 只读查看 PCB：走线、过孔、铺铜、DRC
easyboard release --project demo1 --board stm32-ldo --spec examples/stm32-ldo/spec.json   # 发版核对：导出并核对 Gerber / BOM / 坐标 / IPC 网表，下单文件写到运行目录 release/（build 最后也会跑）
easyboard plan examples/stm32-ldo/spec.json --footprints tests/fixtures/stm32-ldo.footprints.json   # 离线排布与布线计划
easyboard reroute --project demo1 --board stm32-min --spec examples/stm32-min/spec.json   # 按固定方案重布（原位修改，先征得同意）
easyboard selftest                             # 不开编辑器的自检：测试 + 示例规格检查
easyboard golden                               # 规则有意修改后重新生成回归存档
easyboard evidence                             # 把各示例板最近一次通过的结果拷到 docs/evidence
easyboard showcase runs/<运行目录> --meta meta.json   # 生成展示网页到 docs/（GitHub Pages）：许愿原话、模型与对话统计、原理图 / PCB、每步结果、下单文件
```

`build` 加 `--verbose` 打印每步完整摘要。

## 排布与布线由固定脚本完成

模型只负责理解需求、选型、写规格；排布、直连、接地、铺铜、布线参数全部由程序按固定规则算出，换模型运行结果相同：

1. 电气上相关的器件靠在一起放，连接焊盘对齐（去耦电容—电源脚、限流电阻—LED、上下拉电阻—引脚、滤波电容—稳压器）。
2. 能横平竖直就一条直线直连；不行再走 45° 夹角（不用超过 1 mm 的长斜线）。
3. 地：底层整板地，贴片地焊盘就近打过孔；多路电源时顶层按电源域分区铺铜，电源由覆铜连通。
4. 剩下的连接交给编辑器布线引擎，按所选风格完成；布线后核对直连保留、无未连接、DRC 为 0。
5. 布线后打地缝合过孔（两层都有地铜时 2.5 mm 网格），检查每块顶层地铜都接地；散热焊盘按需打过孔。

电源从电源侧开始设计：先建电源树、核对电流预算，电源主干先布并报告最窄处能承载的电流；电源是否铺铜按策略判断（稳压器散热、≥ 1 A、规格指定）。
原理图画好后用 ngspice 仿真电源网络：电源电压、稳压器压差余量 / 电流 / 功耗、LED 电流、电阻功耗、电容耐压、芯片供电范围；
模型全部由立创器件参数换算，不预置。

规则与实测见 [docs/design.md](docs/design.md) 第 5–8 节。离线 `plan` 与 `tests/golden/` 锁定三块示例板的结果。

运行目标、布线风格、信号线宽：开始时问一次由谁决定（`--decide user | agent`）。交给 Agent 时用默认方案；自己决定时：

| 参数 | 选项 | 默认方案 |
| --- | --- | --- |
| `--target` | `new-project` 新建工程 / `new-board` 在已有工程中新建板子 / `modify` 原位修改 | 不存在则新建工程，存在则新建板子 |
| `--route-style` | `chamfer45` / `orthogonal` / `free45` / `free90` | `chamfer45` |
| `--signal-width` | 8 或 10 mil 等，最低 8 | 8 mil |

## 验证

- 回归测试：三块小板（下面「设计规格」中的示例），每次修改后自动跑，保证规则与结果不倒退。
- 真实工程验证（进行中）：工业采集 / 控制节点（ESP32-C3、宽压降压、RS-485、继电器、光耦输入）、双路电机驱动板（大电流、散热）、
  以及复刻已有的真实板子并与人工设计对比。计划与指标见 [docs/acceptance.md](docs/acceptance.md)。

## 设计规格

一份 JSON 描述器件、网络与功能块，格式见 [spec-format.md](easyboard/skills/easyboard/references/spec-format.md)。示例：

- [examples/stm32-min](examples/stm32-min/spec.json)：STM32F103C8T6 最小系统（去耦、BOOT0 下拉、指示灯、SWD）
- [examples/stm32-ldo](examples/stm32-ldo/spec.json)：在上面基础上加 5V 输入与 AMS1117-3.3 稳压，含网络电流与分区铺铜
- [examples/ch340-usb-serial](examples/ch340-usb-serial/spec.json)：USB Type-C 转 TTL 串口（CH340C、CC 下拉、VBUS 电容、电源指示灯、串口排针）

## 运行结果

每次运行在 `runs/<时间>-<工程>/` 留下：

| 文件 | 内容 |
| --- | --- |
| `report.md` / `report.json` | 步骤表与各项结果 |
| `steps/NN_<步骤>.json` | 每一步的输入、输出、耗时 |
| `netlist.enet` | 从编辑器导出的网表 |
| `schematic.png`、`pcb_preview.png` | 给能看图的模型和人 |
| `schematic_preview.md`、`pcb_preview.md` | 字符示意图，给纯文本模型 |
| `pcb_routed.png`、`routing.md` | 布线结果：图（顶层红、底层蓝、过孔绿、直连虚线）与文字版 |
| `routing_plan.json` | 完整布线计划：线宽、直连走线、地过孔、铺铜、引擎参数、电源树 |
| `sim/sim.md`、`sim/sim.cir` | 电源网络仿真结果与 ngspice 模型 |
| `pcb_rules.json` | 网络属性、线宽与依据、分区铺铜 |

## 测试

```sh
easyboard selftest                 # 或 python3 -m unittest discover -s tests
```

31 项测试覆盖排布与布线计划（三块示例板的回归存档）、直连规则、过孔规则、电源策略、仿真、规格检查；不需要打开编辑器。

## 许可

Apache-2.0。第三方 Skill 保留各自许可证。
