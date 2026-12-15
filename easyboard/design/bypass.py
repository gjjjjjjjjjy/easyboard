"""按本版配对追踪去耦支路。几何只提供走线证据，完整回路还需核对平面。"""
from __future__ import annotations

from collections import defaultdict
import json
import re

from .netclass import net_kind


def capacitor_refs(spec):
    from ..library import parts as catalog_parts
    types = {p["lcsc"]:p["kind"] for p in catalog_parts()}
    return {p.ref for p in spec.parts if types.get(p.lcsc) == "C"
                  or (p.lcsc not in types and re.match(r"^(?:C|CAP|EC)(?:[0-9]|_)", p.ref, re.I))}


def placement_intent(run):
    path = run / "pcb_plan.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _ground_exits(pcb, pads, keys):
    """只认同网同层的直接引线。弯折和同层地铜另查，近邻过孔不能证明本脚接地。"""
    from shapely.geometry import LineString, Point
    from ..skills.easyboard.scripts.trace_span import land
    holes = defaultdict(list)
    for i, v in enumerate(pcb["vias"]):
        if v["type"] == 0:
            holes[v["net"]].append((i, Point(v["x"], v["y"])))
    lines = defaultdict(list)
    nets = {pads[key]["net"] for key in keys}
    for t in pcb["lines"]:
        if t["net"] in nets:
            lines[t["net"], t["layer"]].append(LineString([(t["x0"], t["y0"]), (t["x1"], t["y1"])]))
    shapes = {k: land(pads[k]) for k in keys}
    exits = {}
    for key, shape in shapes.items():
        p = pads[key]
        if p["tht"]:
            exits[key] = dict(platedPad=True)
            continue
        net, layer = p["net"], p["layer"]
        direct, peers = {}, set()
        for line in lines[net, layer]:
            if not line.intersects(shape):
                continue
            neighbors = {k:g for k,g in shapes.items() if k != key and pads[k]["net"] == net
                         and pads[k]["layer"] == layer and line.intersects(g)}
            peers.update(neighbors)
            for idx, point in holes[net]:
                if line.distance(point) > 1e-5:
                    continue
                leg = LineString([line.interpolate(line.project(shape.centroid)),point])
                if any(leg.intersects(g) for g in neighbors.values()):
                    continue
                direct[idx] = round(shape.distance(point)*.0254, 4)
        exits[key] = dict(vias=[dict(index=k, edgeToCenterMm=v) for k,v in direct.items()],
                          sameTrace=sorted(peers))
    return exits


def decoupling_intent(spec, plan):
    """布线和复核共用本版配对，显式 near 可指定主芯片之外的供电脚。"""
    pending = []
    pins = spec.pins_by_ref()
    targets = {}
    for cap, pair in plan.get("decapPairs", {}).items():
        owner = plan["main"]
        ground = f"{owner}.{pair['vss']}" if pair["vss"] is not None else None
        targets[cap] = (f"{owner}.{pair['vdd']}", ground, "plan")
    candidates = {}
    capacitors = capacitor_refs(spec)
    for ref, values in pins.items():
        if len(values) != 2 or ref not in capacitors:
            continue
        contacts = {net_kind(net, spec.net_props):f"{ref}.{num}" for num,net in values.items()}
        if set(contacts) != {"power","ground"}:
            continue
        candidates[ref] = contacts
        near = spec.pcb_placement.get(ref,{}).get("near")
        if near:
            if ref in targets and targets[ref][0] == near:
                continue
            if ref in targets:
                pending.append(f"{ref} 指定 near={near}，本次配对为 {targets[ref][0]}，核对供电脚")
            targets[ref] = (near, None, "near")
    return targets, candidates, pending


def inspect_decoupling(spec, pcb, pads, plan, measure, pending):
    targets, candidates, conflicts = decoupling_intent(spec, plan)
    pending.extend(conflicts)
    rows, returns = [], set()
    unattributed = sorted(set(candidates) - targets.keys())
    result = dict(branches=rows, unassigned=unattributed, groundExits={})
    if unattributed:
        pending.append(f"{len(unattributed)} 颗电源对地电容未逐脚分配，区分储能与去耦，见 decoupling.unassigned，按需指定 near")
    if not targets:
        return result
    if measure is None:
        pending.append("去耦支路缺少 CAM 依赖，需按焊盘复量")
        return result
    for cap, (target, vss, source) in targets.items():
        if cap not in candidates:
            pending.append(f"{cap} 配对与电源或地分类不符，核对实际电容和分地")
            continue
        start, ret = candidates[cap]["power"], candidates[cap]["ground"]
        row = dict(cap=start, target=target, ground=ret, vss=vss, source=source)
        rows.append(row)
        required = [start,ret,target]
        if vss:
            required.append(vss)
        missing = [k for k in required if k not in pads or not pads[k]["net"]]
        if missing:
            pending.append(f"{cap} 去耦支路缺少实际焊盘或网络 {missing}")
            continue
        returns.add(ret)
        if vss:
            returns.add(vss)
            if pads[ret]["net"] != pads[vss]["net"]:
                pending.append(f"{ret} 与 {vss} 分属不同地，核实连接点和实际回流")
        net = pads[start]["net"]
        if pads[target]["net"] != net:
            pending.append(f"{start} 与目标 {target} 的实板网络不同")
            continue
        evidence = row
        trace = measure
        if any(fill["net"] == net for fill in pcb["fills"]):
            from ..skills.easyboard.scripts.trace_span import measure_tracks
            row["unmeasured"] = f"{net} 含铺铜，完整回路需核实铜面。trackOnly 仅描述走线"
            evidence = row["trackOnly"] = {}
            trace = measure_tracks
        try:
            route = trace(pcb, net, start, target, geometry=True)
        except ValueError as exc:
            evidence["unmeasured"] = str(exc)
            continue
        through = route["geometry"]["padOrder"][1:-1]
        evidence.update(planarMm=route["landEdgeToEdgeMm"], vias=route["throughViasOnPath"],
                        intermediatePads=through)
        chain = [k for k in through if k.split(".")[0] in candidates]
        if chain:
            pending.append(f"{start} 到 {target} 经过其他电容焊盘 {chain}，复核去耦共用走线")
    for problem in sorted({r["unmeasured"] for r in rows if "unmeasured" in r}):
        pending.append(f"去耦支路待核 {problem}，端点见 decoupling.branches")
    unknown = [r["cap"] for r in rows if r["vss"] is None]
    if unknown:
        pending.append(f"去耦 {unknown} 缺少对应地脚，结合手册逐脚核对 VSS、VSSA 和回流")
    try:
        result["groundExits"] = _ground_exits(pcb, pads, sorted(returns))
    except ValueError as exc:
        pending.append(f"去耦地端几何待 CAM 核对 {exc}")
        return result
    missing, owners = [], defaultdict(list)
    for pad, leg in result["groundExits"].items():
        if leg.get("platedPad"):
            continue
        if not leg["vias"]:
            missing.append(pad)
        for v in leg["vias"]:
            owners[v["index"]].append(pad)
    if missing:
        pending.append(f"地端 {missing} 未见直达地孔的单段引线，核实同层地铜、转折、串接及最终地平面")
    for idx, sharing in owners.items():
        if len(sharing) > 1:
            pending.append(f"{sharing} 共用地过孔 vias[{idx}]，按瞬态电流和回路复核")
    return result
