# 原板迭代与复核

## 先定位改动

核实工程、PCB 编号和授权。首板由编辑器命名，续跑用 `project.board = report.ids.boardName`。串行写，只关自己的会话。重启、删板需同意。见[恢复](recovery.md)。

- 看构建输出或 `easyboard review "$run" --brief`，同板两次完整布线自动逐网对比。指定旧轮用 `--compare-routing "$old"`。复量用 `--brief --recheck-copper`。对照草案用 `--brief --spec spec.json`，看位置差异与新增主地端点。
- 局部已改善就保留，新增或移位的错误查回归。同一位置重复，核实上轮是否改变了相关几何、连接或工况，按证据换策略。交接保留已试方法、实际变化和未解项。
- 离线试排用 `easyboard plan 候选.json --footprints "$run"/steps/*_pcb_prepare.json --out 计划.json`。多案可加 `--compare 其他草案.json …`。可自拟方案。差分扇出卡住时，`--explore 可动位号` 试转和对齐，可选加 `--rsi 6` 让规划器根据反馈累计改动，至多试 6 个候选。按 `--out` 明细核实回归，试排不写原板。
- 原板 `easyboard build spec.json --target modify --decide agent` 保留布局与地孔。改板框、应用新坐标或重建地孔，在获准清除旧板框、线、孔和覆铜后加 `--relayout`。保留手工对象时局部修改。核对 `placementChanges` 和实际地回路。

## 电气评审

- 每轮写入前 `easyboard review --spec spec.json --read-symbols`，离线用同料号的 `--symbols`。按[范围](design-review.md#根据改动派遣)派独立只读电气预审和写后复审，按需加 PCB、验证角色。只传需求、已同意的变更、[任务](design-review.md#评审任务)和证据路径。无法派遣时逐项自查并注明待独立评审。
- 从手册推导首次编程、供电、复位和共享驱动。从空白芯片查专用数据脚、时钟、方向、电平及争用。`easyboard review "$run" --trace J1 U1.2` 换成本板端点，发版加 `--spec spec.json --release "$release"`。按接点集合比对，跨串阻查两端，IPC 长脚号查替代表。全网直段含分支，关键路径按端点量。

## 有问题就复测

- `review` 可批量登记 `--finding KEY "位置、条件、预期、复测方法"`，同版复测后用 `--resolve KEY "原件路径、实测、判据"`。沿用编号，反例重开。无运行目录先随规格记录。
- 功能缺陷优先。各方法在同一工况评审。留可复现版本，重测改动和已过约束。按本版原件量值作结论，区分全板与局部。指定阶段完成即停。
- 仿真看 `simulation.loadCoverage`，按网核实估算、合计和遗漏。直流通过只覆盖所建工况。外载、峰值、同时满载及瞬态按需求验证。缺证据列待核并继续可执行的检查，真实阻塞写明原因和恢复尝试。改变板框、接口或功能取舍时请用户决定。清理本轮临时文件。
