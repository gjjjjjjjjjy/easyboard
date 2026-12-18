# 嘉立创原生布线能力

先按端点、叠层、参考铜和保留范围选择工具。写寻路程序前先核对现有能力，能满足目标就优先调用。特殊扇出、层别或分支可自主处理，简述取舍。

## 选入口

- **同版规格**　[规格](spec-format.md)的 `pcb.routing.differentialPairs[].router` 默认 `planned`。收录叠层的 USB 2.0 外层段可设 `"router":"native"`，配合 `chamfer45` 交给嘉立创极速引擎。指定起止层或 `terminalTap` 的段用 `planned`。其他接口按各自截面和时序设计。
- **已有 PCB**　`easyboard inspect --project P --board B --net P网 N网 --json` 查看 `networks` 中的差分对、等长组、规则和飞线。按引脚核对极性和漏配。网络类决定的线宽与等长组的要求分别核对。无同版规格或需内层、不同阻抗时，按本板规则选择原生作业或局部编辑。
- **铺铜和禁区**　用 `pcb_PrimitivePour` 管理分区和优先级，`pcb_PrimitiveRegion` 区分禁铺、禁线。重铺后看真实填充。负片内电层用 `inspect --net 地网名` 核对归属，正片覆铜计数只含正片。轮廓与地网名只能定位参考层，连续性用实铜核对。按接口复核地铜覆盖，尤其是相邻内层并行走线。

## 直接调用极速引擎时

按本机 CLI 的 `doc api --class-name PCB_Document --method-name startAutoRouting` 确认接口。激活目标 PCB。用 `pcb_Drc.getAllDifferentialPairs()` 查已有配对，缺组时按实际 P/N 网名用 `createDifferentialPair` 补齐并读回。冲突时核实原组，结束后只释放本次创建的临时组。

- `pcb_Document.startAutoRouting` 设 `optimization: 2`（极速），`engineConfig.pairClasses` 用差分名或 P 网名首匹配，具体项放在通配项前。按实际截面给单线宽 `width`、铜边距 `gap`（mil）和允许的层 ID `layers`。
- 保留已有铜用 `existingPrimitiveMode: "keep"` 和 `engineConfig.keepExisting: true`。极速模式按 `engineConfig.skipNets` 排除范围外的网络，核对两极。作业参数中的 `RoutingNets`、`ignoreNets`、`layers` 在此模式无效。`skipPairs` 仅取消配对，仍可能按单线布。范围无法限定时用局部编辑。

## 核对结果

按返回的 `jobId` 查 `getAutoJobStatus`，区分已启动、已完成与失败。EasyBoard 构建可在 `pcb_route` 或 `pcb_reroute` 的 `output.steps` 对照同次 `nativePairs`、`startAutoRouting` 和 `routeStatus`。对照作业前后铜线，区分保留、预布和引擎新增。

实测 P/N 间距、换层与回流，再按器件预算核对[整组数据道与时钟](physical-review.md#总线配长)。创建等长组后仍需量长。若配对已提交但实铜分离，先查匹配顺序、排除网和可用通道，再决定调整规则或改走局部。
