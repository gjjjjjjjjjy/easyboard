# 设计规格格式（spec.json）

```json
{
  "project": { "name": "demo1", "board": "stm32-ldo", "description": "一句话说明与默认假设" },
  "board": { "auto": true, "marginMm": 1.5 },
  "blocks": [ { "name": "MCU 最小系统", "refs": ["U1", "C1"] } ],
  "parts": [ { "ref": "U1", "lcsc": "C8734" }, { "ref": "C1", "lcsc": "C1525" } ],
  "pinNames": { "U1": { "24": "VDD_1", "23": "VSS_1" } },
  "nets": { "3V3": ["U1.24", "C1.1"], "GND": ["U1.23", "C1.2"] },
  "netProps": { "3V3": { "kind": "power", "currentMa": 300, "typicalMa": 60 } },
  "pcb": { "placement": { "H1": { "edge": "top" } }, "power": { "pour": "auto", "ambientC": 25 } }
}
```

| 字段 | 说明 |
| --- | --- |
| `project.name` | 工程名，仅字母、数字、中划线；也是工程目录名 |
| `project.board` | 板子名（在已有工程中新建板子或原位修改时用） |
| `board.auto` / `marginMm` | 板框按器件占用自动确定，四周留边（默认 1.5 mm）；或给 `widthMm` / `heightMm` 固定尺寸 |
| `blocks` | 功能块（中文名写用途），滤波电容与它的芯片同块；原理图按块分区 |
| `parts[].ref` / `lcsc` | 位号（唯一）/ 立创 C 编号（先用 `easyboard parts` 核对） |
| `pinNames` | 芯片引脚名，**按数据手册写**；程序与编辑器符号逐脚核对 |
| `nets` | 网络名 → `位号.引脚号`；一个引脚只属于一个网络；未列出的引脚悬空。引脚号用 `easyboard pins` 查 |
| `netProps.<网>.kind` | power / ground / signal；缺省按名字判断（5V、3V3、VCC…为电源，GND、VSS…为地） |
| `netProps.<网>.currentMa` | 设计（最大）电流，决定线宽；电源网络必写 |
| `netProps.<网>.typicalMa` | 持续电流，用于稳压器功耗与散热判断；不写时按 `currentMa`（偏保守） |
| `netProps.<网>.voltageV` | 电压；名字里读不出时写（如 `VCC_MCU`） |
| `netProps.<网>.source` | 这路电源的来源器件（多个连接器都接这路电源时指定，如 `J1`） |
| `netProps.<网>.pour` | true / false：强制铺 / 不铺电源铜皮；一般不写，由规则判断（散热、≥ 1 A） |
| `netProps.<网>.widthMil` | 强制线宽（一般不写，按电流计算） |
| `pcb.placement.<位号>` | 排布提示：`edge`（连接器靠哪条板边：`left` / `right` / `top` / `bottom`）、`near`（去耦电容靠近主芯片引脚，如 `U1.24`；对其他器件不起作用）、`atMm` + `rotation`（坐标以固定板框左下角为原点，单位 mm，只用于用户给定的机械位置） |
| `pcb.routing` | `style`、`signalWidthMil`（命令行参数优先） |
| `pcb.power` | `pour`：auto（默认）/ off；`ambientC`（默认 25，装外壳可写 40）；`tjLimitC`（默认 100） |
| `schematic.layout` | zones（同页分区，默认）/ pages（每块一页） |

引脚号写封装引脚号（如 LQFP48 的 1–48，Type-C 的 A4B9）；两脚器件写 `1`、`2`，LED 以 `easyboard pins` 为准
（KT-0603R：1 = 阳极，2 = 阴极）。完整示例见 `examples/*/spec.json`。
