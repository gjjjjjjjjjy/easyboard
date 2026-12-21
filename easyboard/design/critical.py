"""以端点拓扑识别关键回路，布局、布线与评审共用。"""
from __future__ import annotations

import math
import re

from ..circuits import USB_ESD
from ..fab import profile
from .netclass import net_kind, POUR_CURRENT_MA, net_props, pcb_net_props
from .sch_layout import is_ground

# 器件内部相连的两只 I/O 引脚。只按实读料号确认，不按位号推断保护器件拓扑。
USB_FEEDTHROUGH = {USB_ESD: {"1":"6", "6":"1", "3":"4", "4":"3"}}


FAST_LABEL = re.compile(r"MIPI|DSI|CSI|LVDS|HDMI|TMDS|PCIE|SS(?:RX|TX)|USB3|RGMII|RMII|SDIO|QSPI|DDR|MDI[0-3_]?")


def fast_candidates(spec):
    """网名或脚名提供线索。只登记候选，不代替芯片的接口标准与叠层。"""
    result = {}
    for net, ends in spec.nets.items():
        names = [net] + [spec.pin_names.get(ref,{}).get(pin,"") for ref,pin in
                         (ep.split(".",1) for ep in ends)]
        for label in names:
            token = label.upper()
            match = FAST_LABEL.search(token)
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
    assignments = {n:(side,p.name) for p in spec.differential_pairs
                   for n,side in ((p.positive,"+"),(p.negative,"-"))}
    contacts, conflicts = {}, []
    for ref, ends in pins.items():
        if not {"A6","A7","B6","B7"} <= ends.keys():
            continue
        pos, neg = ends["A6"], ends["A7"]
        if pos == neg or pos != ends["B6"] or neg != ends["B7"]:
            continue
        if all(net_kind(n,spec.net_props) == "signal" for n in (pos,neg)):
            contacts.setdefault(pos,set()).add("+")
            contacts.setdefault(neg,set()).add("-")
    returns_by_net = {}
    for net, endpoints in spec.nets.items():
        names = [net]
        for ep in endpoints:
            ref, pin = ep.split(".", 1)
            names.append(spec.pin_names.get(ref, {}).get(pin, ""))
        sides = set(contacts.get(net, ()))
        for name in names:
            for sign in re.findall(r"(?:^|[^A-Z0-9])(?:USB(?:FS|HS|[0-9]+)?[_-]?)?D([PMN+-])(?=$|[^A-Z0-9])", name.upper()):
                sides.add("+" if sign in ("P", "+") else "-")
        if sides or net in assignments:
            sign, name = assignments.get(net, (None, None))
            evidence = "".join(sorted(sides))
            usb[net] = {"sign": evidence if evidence else sign, "pins": endpoints, "declared": name is not None,
                        "pair": name, "assignedSign": sign}
            if len(sides)>1 or (sides and sign and sign not in sides):
                conflicts.append(f"{net} 引脚或网名极性 {evidence} 与差分分配 {name} {sign} 需复核")
        info = spec.net_props.get(net, {})
        if net_kind(net, spec.net_props) == "signal":
            grounds = [ep for ep, name in zip(endpoints, names[1:])
                       if re.fullmatch(r"(?:(?:A|D|P)?GND|VSS[ADP]?)(?:_?\d+)?", name, re.I)]
            links = []
            if grounds or is_ground(net):
                for ep in endpoints:
                    r, num = ep.split(".", 1)
                    if re.fullmatch(r"(?:R|L|FB)\d+\w*", r, re.I) and len(pins[r]) == 2:
                        links.extend(r for k, n in pins[r].items()
                                     if k != num and net_kind(n, spec.net_props) == "ground")
            if grounds or links:
                returns_by_net[net] = dict(pins=grounds, links=sorted(links))
                evidence = "、".join(grounds + sorted(links))
                missing.append(f"{net} 含接地端或接地支路 {evidence}，按信号布线。核对分地依据、去耦回流和公共阻抗")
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
    return {"fast": fast, "clocks": clocks, "usb": usb, "power": power, "returnCandidates": returns_by_net,
            "pairConflicts": conflicts, "unclassified": missing + conflicts}


def routing_advice(spec, paths):
    """提前把遗漏的网络、反馈电容和选定的观察区域对应起来。只给出待核对象。"""
    advice = []
    advice.extend(paths["pairConflicts"])
    for net, row in paths["returnCandidates"].items():
        ends = row["pins"] + row["links"]
        advice.append(f"{net} 按信号布线但含接地支路 {'、'.join(ends)}，按原理图复核回流及去耦")
    usb = [n for n, row in paths["usb"].items() if not row["declared"]]
    if usb and spec.copper_layers > 2:
        advice.append(f"USB 候选 {'、'.join(usb)} 尚未声明差分，按真实端点复核两插向和保护器件前后各段")
    for clock in paths["clocks"]:
        legs = list(clock["legs"].values())
        terminals = {q["crystal"] for q in legs}
        required = {p for leg in legs for p in [leg["host"], leg["crystal"], *leg["loads"], *leg["returns"]]}
        hosts = {leg["host"] for leg in legs}
        windows = [w for w in spec.routing.get("reviewWindows", []) if terminals.intersection(w["pins"])]
        if not windows:
            advice.append(f"{clock['ref']} 反馈回路 {'、'.join(sorted(required))}，核对实际隔离与回流")
        for w in windows:
            anchors = set(w["pins"])
            # 晶体本体与负载电容可单独禁铺。安静区才追到芯片脚。
            expected = required - hosts if w["purpose"] == "noPour" else required
            omitted = sorted(expected - anchors)
            extra = sorted(anchors - required)
            if omitted or extra:
                advice.append(f"{clock['ref']} {w['name']} 对照反馈回路，未列锚点 {omitted}，额外锚点 {extra}，核实分区范围")
    if spec.copper_layers >= 4 and paths["power"]:
        planned = [net for net, info in paths["power"].items()
                   if info["high"] or any(spec.net_props.get(net, {}).get(k) for k in ("pourGroups","pourAnchors","pour"))]
        if not planned:
            advice.append("多层板未指定局部电源铜，按入口、变换器和负载分支评估 pourGroups 或走线承载、压降")
    return advice


def priorities(spec):
    paths = critical_paths(spec)
    return {**{n: "power" for n, v in paths["power"].items() if v["high"]},
            **{n: "highSpeed" for n in paths["fast"]},
            **{n: "usb" for n in paths["usb"]},
            **{n: "crystal" for group in paths["clocks"] for n in group["legs"]}}


def straight_segments(name, lines, vias):
    """全网直线合计包括支路，不含圆弧、孔深或覆铜。"""
    length = sum(math.hypot(line["x0"] - line["x1"], line["y0"] - line["y1"]) for line in lines)
    return dict(actual=name, layers=sorted({line["layer"] for line in lines}),
                totalMm=round(length * .0254, 3), viaCount=len(vias),
                minWidthMil=min((line["width"] for line in lines), default=None))


def placement_changes(spec, pcb):
    """按排布器的 0.1 mil 坐标精度复核固定位置，保留手工改动供评审。"""
    fixed = {ref: h for ref, h in spec.pcb_placement.items() if "atMm" in h}
    if not fixed:
        return {}
    if not pcb.get("outline"):
        return None
    origin = pcb["outline"][:2]
    changes = {}
    for ref, hint in fixed.items():
        if ref not in pcb["pads"]:
            changes[ref] = {"missing": True}
            continue
        part = pcb["pads"][ref]
        actual = [round(part[k] - origin[i], 1) for i,k in enumerate(("x", "y"))]
        target = [round(v / .0254, 1) for v in hint["atMm"]]
        angle = part["rotation"] % 360
        requested = int(hint.get("rotation", 0)) % 360
        if actual != target or angle != requested:
            changes[ref] = dict(expectedMil=target, observedMil=actual, expectedDeg=requested, observedDeg=angle)
    return changes


def monitored_nets(spec, paths):
    return sorted(set(paths["fast"]) | set(paths["usb"]) | set(paths["power"]) | set(paths["returnCandidates"])
                  | set(spec.differential_nets) | {n for group in paths["clocks"] for n in group["legs"]})


def actual_nets(spec, pcb):
    """通过焊盘对应编辑器网名，覆盖被自动命名的两脚网络。"""
    by_pin = {ref + "." + str(p["num"]): p["net"] for ref, part in pcb["pads"].items() for p in part["pads"]}
    return sorted({by_pin[pin] for net in monitored_nets(spec, critical_paths(spec))
                   for pin in spec.nets[net] if by_pin.get(pin)})


def inspect_copper(spec, pcb, plan=None):
    """同版原生读回。网总长包含分支，分支路径单独量。保留待查项，不推断起振或载流能力。"""
    paths = critical_paths(spec)
    pending = list(paths["unclassified"])
    if "nativePairNotes" in pcb:
        pending.extend(pcb["nativePairNotes"])
    changes = placement_changes(spec, pcb)
    if changes is None:
        pending.append("缺少板框原点，固定位置待复核")
    elif changes:
        refs = "、".join(sorted(changes)[:8])
        pending.append(f"固定位置与实板有差异 {len(changes)} 件（{refs}），见 placementChanges。"
                       "modify 保留布局和地过孔，已授权按规格重排时加 --relayout；手工调整则核实并同步规格")
    # 覆盖普通信号和自动缩颈，按项目收录的 1 oz 规则筛查，保留原始段索引供不同工艺复量。
    minimum = profile(spec.copper_layers)["drc"]["trackMin"]["1oz"]
    narrow = [i for i, line in enumerate(pcb["lines"]) if line["width"] * .0254 < minimum]
    widths = dict(reference1ozMm=minimum, below=narrow, arcNets=pcb["arcNets"])
    if narrow:
        affected = sorted({pcb["lines"][i]["net"] for i in narrow})
        smallest = min(pcb["lines"][i]["width"] for i in narrow) * .0254
        pending.append(f"{len(narrow)} 段铜线最窄 {smallest:.4f} mm，低于 1 oz 参考 {minimum:g} mm，"
                       f"核对实际层铜厚和工艺，见 trackWidths.below 与原始 lines，涉及 {'、'.join(affected)}")
    if pcb["arcNets"]:
        pending.append(f"弧线宽度需 CAM 复量，涉及 {pcb['arcNets']}")
    metrics, zones = {}, []
    limits = net_props(spec)
    pads = {r + "." + str(p["num"]): p for r, c in pcb["pads"].items() for p in c["pads"]}
    for net in monitored_nets(spec, paths):
        ends = spec.nets[net]
        actual = {pads[p]["net"] for p in ends if p in pads}
        if len(actual) != 1 or "" in actual or any(p not in pads for p in ends):
            pending.append(f"{net} 核对实际焊盘网络与端点 {ends}")
            continue
        name, = actual
        lines = [l for l in pcb["lines"] if l["net"] == name]
        vias = [v for v in pcb["vias"] if v["net"] == name]
        metrics[net] = row = straight_segments(name, lines, vias)
        if net in paths["returnCandidates"]:
            row["returnCandidate"] = paths["returnCandidates"][net]
        if name in pcb["arcNets"]:
            pending.append(f"{net} 含圆弧，直段统计未覆盖弧长")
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
    for net, branch in paths["returnCandidates"].items():
        if net not in metrics or not branch["links"] or not branch["pins"]:
            continue
        row = metrics[net]
        row["returnSpans"] = []
        if measure is None:
            pending.append(f"{net} 地脚到跨接器件缺 CAM 量测")
            continue
        ends = [pin for pin in spec.nets[net] if pin.split(".")[0] in branch["links"]]
        for start in branch["pins"]:
            for stop in ends:
                try:
                    leg = measure(pcb, row["actual"], start, stop)
                except ValueError as exc:
                    pending.append(f"{start} 到 {stop} 待 CAM 复核 {exc}")
                else:
                    row["returnSpans"].append({k:leg[k] for k in ("from","to","landEdgeToEdgeMm","throughViasOnPath")})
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
        undeclared = sorted(n for n, info in paths["usb"].items() if not info["declared"])
        if undeclared:
            pending.append(f"{'、'.join(undeclared)} USB 候选未声明差分，按芯片及接口脚核实每段及两个插向")
        if measure is None:
            pending.append("USB 双向整链需要 CAM 复量")
        else:
            signs = {metrics[n]["actual"]: info["sign"] for n, info in paths["usb"].items() if n in metrics}
            links = usb_spans(signs, pcb, measure, pending)
    for link in links:
        legs = link["dp"] + link["dm"]
        involved = {leg["net"] for leg in legs}
        via_counts = [sum(leg["throughViasOnPath"] for leg in path) for path in (link["dp"], link["dm"])]
        link["viaCounts"] = via_counts
        assigned = {(metrics[p.positive]["actual"],metrics[p.negative]["actual"]):p for p in spec.differential_pairs
                    if p.positive in metrics and p.negative in metrics}
        segments = [(dp["net"],dm["net"]) for dp,dm in zip(link["dp"],link["dm"])]
        declared = [assigned[s] for s in segments if s in assigned]
        link["assignments"] = [dict(positive=a,negative=b,pair=assigned[a,b].name if (a,b) in assigned else None)
                               for a,b in segments]
        if declared:
            link["segmentLimitsMm"] = {p.name:p.max_skew_mm for p in declared}
        label = f"{link['port']} {link['face']} 面至 {link['candidate']}"
        if len(link["dp"]) != len(link["dm"]):
            pending.append(f"{label} 两极分段数不同，逐段确认器件和差分分配")
        elif len(declared) != len(segments):
            unmatched = [f"{a}/{b}" for a,b in segments if (a,b) not in assigned]
            pending.append(f"{label} 真实 P/N 段 {'、'.join(unmatched)} 缺对应差分分配，核对极性、跨段及端点")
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
    physical_zones = inspect_zones(spec, pcb, pads, pending, power_nets=paths["power"])
    from .bypass import inspect_decoupling
    decoupling = inspect_decoupling(spec, pcb, pads, {} if plan is None else plan, measure, pending)
    if "nativeNetworks" in pcb:
        from .native_checks import network_notes
        pending.extend(network_notes(pcb["nativeNetworks"], pcb["plannedPours"], spec.differential_pairs, metrics))
    from .route_shape import trace_review, trace_summary
    traces = trace_review(pcb, pcb["pads"], net_props=pcb_net_props(spec, pcb["pads"], limits))
    if any(traces[key] for key in ("rightAngles", "acuteAngles", "shortChamfers", "inlineBumps", "necks")):
        pending.append(trace_summary(traces) + "，见 traceReview 逐点核对，重开原板复测")
    result = {"traceReview": traces, "zones": physical_zones, "assembly": assembly, "nets": metrics, "clockWindows": zones, "usbSpans": links,
            "decoupling": decoupling, "usbAssignments": paths["usb"],
            "trackWidths": widths, "placementChanges": changes,
            "edgeGaps": assembly_gaps(pcb), "pending": pending}
    if "nativeNetworks" in pcb:
        from .crosstalk import live_review, separated_pairs
        xt = live_review(spec, paths, metrics, pcb)
        if xt:
            result["crosstalk"] = xt
            if "pairCoverage" in xt:
                isolated = separated_pairs(xt["pairCoverage"])
                if isolated:
                    pending.append("差分实铜未见同层近邻平行直段 " + "、".join(isolated)
                                   + "，检查通道、换层和实际间距，弧段另量")
    return result



def usb_spans(signs, pcb, measure, pending):
    """从 Type-C 沿串阻、已知直通保护器件到候选 IC。只累计外部铜线。"""
    results = []
    physical = {r: {str(p["num"]): p["net"] for p in part["pads"]} for r, part in pcb["pads"].items()}
    for ref, pins in physical.items():
        if not {"A6", "B6", "A7", "B7"} <= pins.keys() or not any(pins[k] for k in ("A6", "B6", "A7", "B7")):
            continue
        if not any(pins[key] in signs for key in ("A6","B6","A7","B7")):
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
                        through = USB_FEEDTHROUGH.get(pcb["pads"][r].get("lcsc"))
                        resistor = re.fullmatch(r"R\d+\w*", r, re.I) and len(terminals) == 2
                        series = through is not None or resistor
                        if not series and not re.fullmatch(r"(?:U|IC)\d+\w*", r, re.I):
                            continue
                        for num, n in terminals.items():
                            if n != net:
                                continue
                            end = f"{r}.{num}"
                            if through is not None:
                                other = through.get(num)
                                if other is None or other not in terminals:
                                    pending.append(f"{origin} 经 {end} 未找到对应的直通 I/O，核对保护器件脚号")
                                    continue
                                nxt = terminals[other]
                                if nxt == net:
                                    continue  # 同网并接，直接量至接收芯片
                                if nxt not in signs:
                                    pending.append(f"{origin} 经 {end} 至 {r}.{other} 后缺可追踪的 USB 网络")
                                    continue
                            elif resistor:
                                other, = (p for p in terminals if p != num)
                                nxt = terminals[other]
                                if nxt not in signs:
                                    continue
                            if series and signs[nxt] != ("+" if index == "6" else "-"):
                                pending.append(f"{origin} 经 {end} 至 {r}.{other} 的 USB 极性异常，核对脚号")
                                continue
                            try:
                                step = measure(pcb, net, start, end)
                            except ValueError as exc:
                                pending.append(f"{origin} 至 {end} 待 CAM 复量，{exc}")
                                continue
                            legs = previous + [{k: step[k] for k in ("net", "from", "to", "landEdgeToEdgeMm", "throughViasOnPath")}]
                            if series:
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
