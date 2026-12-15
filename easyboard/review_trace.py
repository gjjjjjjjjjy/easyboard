"""按端点从指定构建提取证据。只读，所有长度按选中版次重新计算。"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .design.critical import straight_segments
from .release import decode_text, parse_ipc
from .review import read_json, review_context


def pin_trace(run: Path, targets: list[str], spec: Path | None = None, release: Path | None = None) -> dict:
    context = review_context(spec, run, release, [], all_pins=True)
    if spec is not None and context["spec"]["state"] != "matched":
        raise ValueError("工作规格与构建快照未确认同版，单独查询原件请省略 --spec")
    if context.get("netlistState") != "observed":
        raise ValueError("本版缺实际网表引脚，请核对构建目录中的 netlist.enet")
    devices = context["pins"]
    pins = {p["pin"]: p for device in devices.values() for p in device["pins"]}
    selected = {}
    for target in targets:
        if target in devices:
            selected.update({p["pin"]: p for p in devices[target]["pins"]})
        elif target in pins:
            selected[target] = pins[target]
        else:
            raise ValueError(f"本版网表缺少 {target}")
    peers = defaultdict(list)
    for pin, info in pins.items():
        if info["net"]:
            peers[info["net"]].append(pin)

    source = run
    ipc = {}
    if "release" in context:
        evidence = context["release"]
        if evidence["state"] != "matched":
            raise ValueError(evidence["reason"])
        folder = Path(evidence["directory"])
        source = folder.parent
        files = list(folder.glob("*.356a"))
        if len(files) != 1:
            raise ValueError(f"{folder} 需明确唯一的 IPC 文件，实际 {len(files)} 个")
        parsed = parse_ipc(decode_text(files[0].read_bytes()))
        if not parsed["header"] or not parsed["pins"]:
            raise ValueError(f"{files[0]} 缺 IPC 文件头或引脚")
        ipc = parsed["pins"]

    copper = source / "critical-copper.json"
    pads = defaultdict(set)
    has_copper = copper.is_file()
    if has_copper:
        pcb = read_json(copper)
        for ref, component in pcb["pads"].items():
            for pad in component["pads"]:
                pads[f"{ref}.{pad['num']}"].add(pad["net"])
    rows = []
    traces = {}
    for endpoint, pin in selected.items():
        row = dict(pin, pcb=sorted(pads[endpoint], key=str))
        if ipc:
            row["ipc"] = ipc.get(endpoint)
        rows.append(row)
        net = pin["net"]
        if not net or net in traces:
            continue
        ends = peers[net]
        result = traces[net] = {"endpoints": ends}
        names = {n for p in ends for n in pads[p]}
        if has_copper and len(names) == 1 and all(len(pads[p]) == 1 for p in ends) and all(names):
            name, = names
            lines = [line for line in pcb["lines"] if line["net"] == name]
            vias = [v for v in pcb["vias"] if v["net"] == name]
            result["copper"] = straight_segments(name, lines, vias)
            result["hasArc"] = name in pcb["arcNets"]
    return dict(run=run.name, pcbUuid=context["pcbUuid"], copperSource=source.name if has_copper else None,
                ipcSource=source.name if ipc else None, pins=rows, nets=traces)


def render_trace(data: dict) -> str:
    source = data["copperSource"] if data["copperSource"] else "缺读回"
    ipc = data["ipcSource"] if data["ipcSource"] else "未核对"
    lines = [f"{data['run']} · PCB {data['pcbUuid']} · 铜 {source} · IPC {ipc}",
             "端点 / 符号名 / 原理图 / PCB / IPC（长脚号可能改名）"]
    for p in data["pins"]:
        term = p["net"] if p["net"] else "悬空"
        pcb = ",".join(n if n else "无网" for n in p["pcb"]) if p["pcb"] else "缺焊盘"
        ip = p["ipc"] if p.get("ipc") else "待核"
        lines.append(f"{p['pin']} {p['name']} {term} / {pcb} / {ip}")
    lines.append("同网端点 · 直段总长含分支，不含弧、孔深和铺铜。按手册核对功能，差分整链另量。")
    for net, info in data["nets"].items():
        ends = info["endpoints"]
        brief = " ".join(ends[:10])
        if len(ends) > 10:
            brief += f" …共 {len(ends)} 脚，--json 展开"
        detail = "铜线待核"
        if "copper" in info:
            row = info["copper"]
            detail = f"{row['totalMm']} mm / {row['viaCount']} 孔"
            if info["hasArc"]:
                detail += "，另有圆弧"
        lines.append(f"{net} {brief} · {detail}")
    return "\n".join(lines)
