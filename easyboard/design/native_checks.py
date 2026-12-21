"""将编辑器原生量测与 EasyBoard 的端点、铜线及铺铜计划对照。"""
from __future__ import annotations


def schematic_notes(pages):
    def label(component):
        return component.get("designator", component["primitiveId"])

    notes = []
    for page in pages:
        for pair in page["overlaps"]:
            a, b = label(pair["componentA"]), label(pair["componentB"])
            notes.append(f"{page['name']} 原理图疑似重叠 {a}、{b}，核对符号外框")
        unchecked = [label(c) for c in page["uncheckedComponents"]]
        if unchecked:
            notes.append(f"{page['name']} 原理图未取得包围盒 " + "、".join(unchecked))
    return notes


def pour_notes(planned, observed):
    """按图元 ID 配对，比较同一层的相对顺序。编辑器可以重新编号。"""
    by_id = {p["id"]: p for p in observed}
    layers = {}
    notes = []
    for item in planned:
        layer, net, key = item["layer"], item["net"], item["id"]
        p = by_id.get(key)
        label = f"覆铜 {net} 层 {layer} ID {key}"
        if p is None:
            notes.append(f"{label} 未读回")
            continue
        if (p["layer"], p["net"]) != (layer, net):
            notes.append(f"{label} 实际为 {p['net']} 层 {p['layer']}")
            continue
        if not p["fillCount"]:
            notes.append(f"{label} 未铺出铜皮")
        if type(p.get("actualPriority")) is not int:
            notes.append(f"{label} 优先级未读回")
            continue
        layers.setdefault(layer, []).append((item["priority"], p["actualPriority"], f"{net}({key})"))
    for layer, rows in layers.items():
        rows.sort()
        for left, right in zip(rows, rows[1:]):
            if left[1] >= right[1]:
                notes.append(f"覆铜优先级 层 {layer} 应先 {left[2]} 再 {right[2]}，实际序号 {left[1]}、{right[1]}")
    return notes


def native_pair_notes(steps):
    """只解释本作业明确返回的计数。实际匹配段和回流仍按实铜核对。"""
    for step in steps:
        if not step["name"].startswith("nativePairResult:"):
            continue
        if not step["ok"]:
            yield f"原生差分作业日志读取失败 {step['error']}"
            continue
        job = step["value"]
        prefix = f"原生差分作业 {job['jobId']}"
        c = job.get("counts")
        if c is None:
            yield f"{prefix} 缺配对计数，按实铜核对"
        elif c["failed"] or c["states"] == 0:
            yield f"{prefix} 配对失败 {c['failed']}/{c['edges']}，pair states {c['states']}，按实铜核对"
        if job["samePart"]:
            yield f"{prefix} 曾判同一器件 {'、'.join(job['samePart'])}，核对端点位号和脚号"


def network_notes(snapshot, planned, pairs, metrics):
    notes = pour_notes(planned, snapshot["pours"])
    for name, entry in snapshot["ratlines"].items():
        notes.append(f"{name} 有 {entry['count']} 条飞线，检查端点和实际连通")
    traces = {item["actual"]: item for item in metrics.values()}
    for row in snapshot["details"]:
        name = row["name"]
        if row.get("missing"):
            notes.append(f"PCB 未找到网络 {name}")
            continue
        if "rule" not in row:
            notes.append(f"{name} 未读回网络规则")
        if name in traces:
            trace = traces[name]
            observed_layers = sorted(layer["layer"] for layer in row["tracks"])
            vias = row["primitives"].get("Via", 0)
            if (observed_layers, vias) != (trace["layers"], trace["viaCount"]):
                notes.append(f"{name} 按网读回直线层 {observed_layers}、过孔 {vias}，"
                             f"整板读回为 {trace['layers']}、{trace['viaCount']}，请在同版复测")
            trace["nativeTotalMm"] = round(row["lengthMil"] * .0254, 3)
            trace["equalLengthGroups"] = row["equalLengthGroups"]
    for pair in pairs:
        if pair.positive not in metrics or pair.negative not in metrics:
            continue  # 端点缺失由实铜检查单独报告。
        wanted = (metrics[pair.positive]["actual"], metrics[pair.negative]["actual"])
        for group in snapshot["pairs"]:
            actual = (group["positiveNet"], group["negativeNet"])
            if set(actual).intersection(wanted) and actual != wanted:
                notes.append(f"{pair.name} 差分分配冲突，规格正负 {wanted}，编辑器 {group['name']} 为 {actual}")
    return notes
