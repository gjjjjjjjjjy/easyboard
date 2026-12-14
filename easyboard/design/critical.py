"""以端点拓扑识别关键回路，布局、布线与评审共用。"""
from __future__ import annotations

import math
import re

from .netclass import net_kind, POUR_CURRENT_MA, net_props


def fast_candidates(spec):
    """网名或脚名提供线索。只登记候选，不代替芯片的接口标准与叠层。"""
    result = {}
    for net, ends in spec.nets.items():
        names = [net] + [spec.pin_names.get(ref,{}).get(pin,"") for ref,pin in
                         (ep.split(".",1) for ep in ends)]
        for label in names:
            token = label.upper()
            match = re.search(r"MIPI|DSI|CSI|LVDS|HDMI|TMDS|PCIE|SS(?:RX|TX)|USB3|RGMII|RMII|SDIO|QSPI|DDR|MDI[0-3_]?", token)
            if match:
                result[net] = dict(label=label, family=match[0], pins=ends)
                break
    return result


def critical_paths(spec):
    pins = spec.pins_by_ref()
    clocks, usb, power, missing = [], {}, {}, []
    for part in spec.parts:
        ref = part.ref
        if re.fullmatch(r"(?:BZ|BUZ|BUZZER|SPK|LS)\d+\w*",ref,re.I):
            missing.append(f"{ref} 核对声孔和通气孔朝向、机壳开孔和遮挡，侧向出音核实对应板边")
        if re.fullmatch(r"(?:BT|BAT)\d+\w*",ref,re.I):
            missing.append(f"{ref} 核对电池座进出方向、取放行程、接触面和极性")
    pair_names = spec.differential_nets
    for net, endpoints in spec.nets.items():
        names = [net]
        for ep in endpoints:
            ref, pin = ep.split(".", 1)
            names.append(spec.pin_names.get(ref, {}).get(pin, ""))
        sides = set()
        for name in names:
            for sign in re.findall(r"(?:^|[^A-Z0-9])(?:USB(?:FS|HS|[0-9]+)?[_-]?)?D([PMN+-])(?=$|[^A-Z0-9])", name.upper()):
                sides.add("+" if sign in ("P", "+") else "-")
        if sides:
            usb[net] = {"sign": "".join(sorted(sides)), "pins": endpoints, "declared": net in pair_names}
        info = spec.net_props.get(net, {})
        if info.get("currentMa", 0) >= POUR_CURRENT_MA or info.get("kind") == "power" or net_kind(net, spec.net_props) == "power":
            power[net] = {"pins": endpoints, "currentMa": info.get("currentMa"), "source": info.get("source"),
                          "high": info.get("currentMa", 0) >= POUR_CURRENT_MA}

    for ref, assignment in sorted(pins.items()):
        if not re.fullmatch(r"(?:XTAL|X|Y|XT)\d+\w*", ref, re.I):
            continue
        signals = {net: f"{ref}.{num}" for num, net in assignment.items()
                   if net_kind(net, spec.net_props) == "signal"}
        if len(signals) != 2:
            missing.append(f"{ref} 核对有源输出、晶体或其他器件的实际类型与连接")
            continue
        shared = set.intersection(*({p.split(".")[0] for p in spec.nets[n]} for n in signals))
        hosts = sorted(r for r in shared - {ref} if len(pins[r]) > 2)
        if len(hosts) != 1:
            missing.append(f"{ref} 按手册追踪串联器件及振荡器两端，未找到唯一驱动芯片")
            continue
        owner, legs = hosts[0], {}
        for net, terminal in signals.items():
            caps, ground = [], []
            for ep in spec.nets[net]:
                r = ep.split(".")[0]
                if re.fullmatch(r"(?:CAP|C)\d+\w*", r, re.I):
                    for num, n in pins[r].items():
                        if net_kind(n, spec.net_props) == "ground":
                            caps.append(ep)
                            ground.append(f"{r}.{num}")
            ends = [ep for ep in spec.nets[net] if ep.split(".")[0] == owner]
            if len(ends) == 1:
                legs[net] = dict(host=ends[0], crystal=terminal, loads=caps, returns=ground)
        if len(legs) == 2:
            clocks.append(dict(ref=ref, owner=owner, legs=legs))
        else:
            missing.append(f"{ref} 需核实振荡引脚映射")
    covered = {n for group in clocks for n in group["legs"]}
    for n, eps in spec.nets.items():
        labels = [n] + [spec.pin_names.get(r, {}).get(k, "") for r, k in (p.split(".", 1) for p in eps)]
        if n not in covered and any(re.search(r"(OSC|XTAL|XIN|XOUT)", s, re.I) for s in labels):
            missing.append(f"{n} 时钟候选，核对器件类型、串联支路与参考地")
    fast = fast_candidates(spec)
    for net, candidate in fast.items():
        missing.append(f"{net} 高速候选 {candidate['label']}，按接口核对极性、时序组、阻抗及参考层，USB2 规则不证明该接口合格")
    return {"fast": fast, "clocks": clocks, "usb": usb, "power": power, "unclassified": missing}


def priorities(spec):
    paths = critical_paths(spec)
    return {**{n: "power" for n, v in paths["power"].items() if v["high"]},
            **{n: "highSpeed" for n in paths["fast"]},
            **{n: "usb" for n in paths["usb"]},
            **{n: "crystal" for group in paths["clocks"] for n in group["legs"]}}


def inspect_copper(spec, pcb):
    """同版原生读回。网总长包含分支，分支路径单独量。保留待查项，不推断起振或载流能力。"""
    paths = critical_paths(spec)
    pending = list(paths["unclassified"])
    metrics, zones = {}, []
    limits = net_props(spec)
    pads = {r + "." + str(p["num"]): p for r, c in pcb["pads"].items() for p in c["pads"]}
    for net in sorted(set(paths["fast"]) | set(paths["usb"]) | set(paths["power"]) | set(spec.differential_nets)
                      | {n for group in paths["clocks"] for n in group["legs"]}):
        ends = spec.nets[net]
        actual = {pads[p]["net"] for p in ends if p in pads}
        if len(actual) != 1 or "" in actual or any(p not in pads for p in ends):
            pending.append(f"{net} 核对实际焊盘网络与端点 {ends}")
            continue
        name, = actual
        lines = [l for l in pcb["lines"] if l["net"] == name]
        vias = [v for v in pcb["vias"] if v["net"] == name]
        layers = sorted({l["layer"] for l in lines})
        length = sum(math.hypot(l["x0"]-l["x1"], l["y0"]-l["y1"]) for l in lines)
        metrics[net] = row = dict(actual=name, layers=layers, totalMm=round(length*.0254, 3),
                                  viaCount=len(vias), minWidthMil=min((l["width"] for l in lines), default=None))
        if name in pcb["arcNets"]:
            pending.append(f"{net} 含圆弧，直段统计未覆盖弧长")
        if net in paths["usb"] and not paths["usb"][net]["declared"]:
            pending.append(f"{net} USB 候选未声明差分，按芯片及接口脚核实每段及两个插向")
        if net in paths["power"]:
            rail = paths["power"][net]
            row["currentMa"] = rail["currentMa"]
            if rail["currentMa"] is None:
                pending.append(f"{net} 缺最大同时负载，核算供电、回流、浪涌")
            if rail["high"]:
                width = limits[net]["widthMil"]
                row["narrowSegments"] = [[l["layer"], l["x0"], l["y0"], l["width"]] for l in lines if l["width"] < width]
                pending.append(f"{net} {rail['currentMa']} mA，逐段对照支路电流、{width} mil 主干、覆铜、换层与返回地")
    try:
        from ..skills.easyboard.scripts.trace_span import measure
    except ModuleNotFoundError as exc:
        if exc.name != "shapely":
            raise
        if paths["clocks"]:
            pending.append("需安装 easyboard[cam] 或用 CAM 实测晶振支路")
        measure = None
    for group in paths["clocks"]:
        ref, legs = group["ref"], group["legs"]
        points = []
        for n, leg in legs.items():
            if n not in metrics:
                continue
            row = metrics[n]
            if row["viaCount"] or len(row["layers"]) != 1:
                pending.append(f"{ref} {n} 直段共 {row['totalMm']} mm，{row['viaCount']} 孔，层 {row['layers']}，优先重排反馈回路")
            for key in [leg["host"], leg["crystal"], *leg["loads"], *leg["returns"]]:
                if key in pads:
                    points.append((pads[key]["x"], pads[key]["y"]))
            row["branches"] = []
            if measure is not None:
                for end in [leg["crystal"], *leg["loads"]]:
                    try:
                        measured = measure(pcb, row["actual"], leg["host"], end)
                    except ValueError as exc:
                        pending.append(f"{ref} {n} {end} 待 CAM 复量，{exc}")
                    else:
                        row["branches"].append({k: measured[k] for k in ("from", "to", "landEdgeToEdgeMm", "throughViasOnPath")})
        if not points:
            continue
        xs, ys = zip(*points)
        box = (min(xs), min(ys), max(xs), max(ys))
        from .direct_route import seg_rect
        exempt = {metrics[n]["actual"] for n in legs if n in metrics}
        foreign = sorted({(l["layer"], l["net"]) for l in pcb["lines"] if l["net"] not in exempt
                          and net_kind(l["net"], spec.net_props) != "ground"
                          and seg_rect((l["x0"], l["y0"]), (l["x1"], l["y1"]), box) <= l["width"]/2})
        zones.append(dict(ref=ref, padCenterBoxMil=box, projectedTracks=foreign))
        pending.append(f"{ref} 焊盘中心包围框投影内有 {len(foreign)} 组其他层/网，逐层核实隔离、负载地至芯片地的回流和厂家要求")
    links = []
    if paths["usb"]:
        if measure is None:
            pending.append("USB 双向整链需要 CAM 复量")
        else:
            links = usb_spans({metrics[n]["actual"] for n in paths["usb"] if n in metrics}, pcb, measure, pending)
    for link in links:
        legs = link["dp"] + link["dm"]
        involved = {leg["net"] for leg in legs}
        via_counts = [sum(leg["throughViasOnPath"] for leg in path) for path in (link["dp"], link["dm"])]
        link["viaCounts"] = via_counts
        declared = [p for p in spec.differential_pairs if all(n in metrics for n in (p.positive,p.negative))
                    and {metrics[p.positive]["actual"],metrics[p.negative]["actual"]} <= involved]
        if declared:
            link["segmentLimitsMm"] = {p.name:p.max_skew_mm for p in declared}
        label = f"{link['port']} {link['face']} 面至 {link['candidate']}"
        if via_counts[0] != via_counts[1]:
            pending.append(f"{label} 过孔数 {via_counts} 不对称，计入层间长度和回流")
        if len(declared) != 1 or len(involved) != 2:
            pending.append(f"{label} 平面差 {link['planarSkewMm']} mm，需按整链预算核对多段与分支")
        elif link["planarSkewMm"] > declared[0].max_skew_mm:
            pending.append(f"{label} 平面差 {link['planarSkewMm']} mm 超过 {declared[0].max_skew_mm} mm")
    from .assembly import evaluate, messages
    assembly = evaluate(pcb["pads"], pcb.get("bodies", {}), pcb.get("rotationDirection","ccw"))
    pending.extend(messages(assembly))
    pending.extend(pcb.get("bodyReadErrors", []))
    from .physical_zones import inspect_zones
    physical_zones = inspect_zones(spec, pcb, pads, pending)
    return {"zones": physical_zones, "assembly": assembly, "nets": metrics, "clockWindows": zones, "usbSpans": links,
            "edgeGaps": assembly_gaps(pcb), "pending": pending}



def usb_spans(paths, pcb, measure, pending):
    """按 Type-C 的标准脚号沿串阻到实读 IC，保留所有候选终点，分清支路。"""
    results = []
    physical = {r: {str(p["num"]): p["net"] for p in part["pads"]} for r, part in pcb["pads"].items()}
    for ref, pins in physical.items():
        if not {"A6", "B6", "A7", "B7"} <= pins.keys() or not any(pins[k] for k in ("A6", "B6", "A7", "B7")):
            continue
        if not all(pins["A"+n] and pins["A"+n] == pins["B"+n] for n in ("6","7")) or pins["A6"] == pins["A7"]:
            pending.append(f"{ref} 两种插向的 D+/D− 连通关系异常，按端子图核对")
            continue
        targets = {}
        for index in ("6", "7"):
            for face in ("A", "B"):
                origin = f"{ref}.{face}{index}"
                stack = [(origin, pins[face+index], (), [])]
                while stack:
                    start, net, seen, previous = stack.pop()
                    for r, terminals in physical.items():
                        if r in (ref, start.split(".")[0]) or net in seen:
                            continue
                        resistor = re.fullmatch(r"R\d+\w*", r, re.I) and len(terminals) == 2
                        if not resistor and not re.fullmatch(r"(?:U|IC)\d+\w*", r, re.I):
                            continue
                        for num, n in terminals.items():
                            if n != net:
                                continue
                            end = f"{r}.{num}"
                            if resistor:
                                other, = (p for p in terminals if p != num)
                                nxt = terminals[other]
                                if not nxt or nxt not in paths:
                                    continue
                            try:
                                step = measure(pcb, net, start, end)
                            except ValueError as exc:
                                pending.append(f"{origin} 至 {end} 待 CAM 复量，{exc}")
                                continue
                            legs = previous + [{k: step[k] for k in ("net", "from", "to", "landEdgeToEdgeMm", "throughViasOnPath")}]
                            if resistor:
                                stack.append((f"{r}.{other}", nxt, (*seen,net), legs))
                            else:
                                targets.setdefault((face, r), {}).setdefault(index, []).append(legs)
        for (face, owner), sides in targets.items():
            if any(len(sides.get(k, [])) != 1 for k in ("6","7")):
                pending.append(f"{ref} {face} 面到 {owner} 的分支需逐脚核对")
                continue
            dp, dm = sides["6"][0], sides["7"][0]
            sums = [sum(x["landEdgeToEdgeMm"] for x in branch) for branch in (dp, dm)]
            results.append(dict(port=ref, face=face, candidate=owner, dp=dp, dm=dm,
                                planarSkewMm=round(abs(sums[0]-sums[1]),4)))
        if not any(row["port"] == ref and row["face"] == "A" and
                   any(b["port"] == ref and b["face"] == "B" and b["candidate"] == row["candidate"]
                       for b in results) for row in results):
            pending.append(f"{ref} 缺两种插向到同一接收端的完整铜线测量")
    return results


def assembly_gaps(pcb):
    """测量板边器件到其他器件的最小焊盘框净距，不推断壳体净空。"""
    from .pcb_place import _pad_extent, _rect_gap, edge_kind
    bounds = {}
    for ref, part in pcb["pads"].items():
        extents = [_pad_extent(p) for p in part["pads"]]
        if extents:
            bounds[ref] = tuple(f(b[i] for b in extents) for i,f in enumerate((min,min,max,max)))
    gaps = []
    for ref, rect in bounds.items():
        if len(bounds) < 2 or edge_kind(ref, pcb["pads"][ref]) is None:
            continue
        gap, other = min((_rect_gap(rect, b), r) for r,b in bounds.items() if r != ref)
        gaps.append(dict(ref=ref, other=other, padBoxGapMm=round(gap*.0254, 3)))
    return sorted(gaps, key=lambda row: row["padBoxGapMm"])
