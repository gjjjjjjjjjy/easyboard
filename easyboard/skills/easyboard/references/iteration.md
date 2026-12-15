# 原板迭代与复核

## 只补当前缺口

- 核对工程、PCB 编号和授权。首板名取 `report.ids.boardName`。串行写入，只关自己的会话。重启或删板先征得同意。见[恢复](recovery.md)。
- 续跑用 `easyboard review "$run" --brief`。指定旧轮加 `--compare-routing "$old"`，看草案差异加 `--spec spec.json`。复量铜线单独加 `--recheck-copper`。需跨页核对时用 `--all-pages` 一次读完。用位号、网络或步骤定位原件。
- 试排用 `easyboard plan spec.json --footprints "$run"/steps/*_pcb_prepare.json --out 计划.json`，可选 `--compare 其他草案.json` 或 `--explore 可动位号 --rsi 3`。先看实际变动，重复受阻就查同一几何、邻网或工况。保留成果，交接已试方法和剩余问题。
- `easyboard build spec.json --target modify --decide agent` 保留布局与地孔。改板框、应用坐标或重建地孔时，获准清除原板框、走线、孔和覆铜后加 `--relayout`。保留手工对象时局部修改。查 `placementChanges` 和回流。

## 电气与交付

- 有规格时用 `easyboard review --spec spec.json --read-symbols`，同料号离线用 `--symbols`。原生导入可直接核对同版原理图、焊盘网络与叠层，重布前保留电源及禁区用途。按[范围](design-review.md#根据改动派遣)派独立只读电气预审和写后复审，按需加 PCB、验证角色。只传需求、已同意变更、[任务](design-review.md#评审任务)和证据路径。无法派遣时逐项自查并注明待独立评审。
- 按手册核首次编程、复位、电平和总线争用。用 `review "$run" --trace 位号` 按端点查线，跨串阻逐段量，IPC 长脚号查替代表。有规格时发版用 `review "$run" --spec spec.json --release "$release"`，原生工程直接比对导出的网表与制造文件。
- 用 `--finding KEY "位置、条件、预期、复测方法"` 记录问题，`--resolve KEY "同版原件、实测和判据"` 记录复测。反例重开。先修功能，重测受影响和已过回路。
- 核 `simulation.loadCoverage` 的分项和总量。直流只覆盖建模工况，外载、同时满载、峰值和瞬态按需另验。交付尺寸、器件数、过孔、隐藏位号和未测项。真实阻塞报告原因与恢复尝试。变更板框、接口或功能取舍请用户决定，清理临时文件。
