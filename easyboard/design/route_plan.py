"""固定布线方案：由规格与焊盘坐标算出完整的布线计划，纯计算、不连接编辑器。

顺序（每一步规则见对应模块）：
  1 网络属性与线宽（netclass）：规格网络映射到 PCB 网络名（本地网络在 PCB 上是自动名）。
  2 直连（direct_route）：靠在一起的器件先横平竖直直连，不行走 45° 夹角。
  3 地过孔（ground）：贴片地焊盘就近打孔到地平面，避开直连走线。
  4 铺铜（power、pours）：只在需要时给电源铺局部铜皮（散热 / 大电流 / 指定），底层整板地，顶层空余处铺地。
  5 布线引擎参数（routing）：剩余连接按所选风格自动布线，保留已有走线。电源分域时电源网络先靠覆铜连接，
    DRC 报「未连接」再由补线引擎补上。
同样的规格和焊盘坐标得到同样的计划，写入运行目录的 routing_plan.json，编辑器脚本 pcb_route.js 只负责执行。
单位 mil。
"""
from __future__ import annotations

import math

from .differential import COPLANAR_CLEAR, pair_breakouts, plan_pairs, route_pairs, track_segments
from .direct_route import plan_direct, plan_ground_links
from .ground import VIA_DIA, VIA_HOLE, dense_spoke_widths, plan_ground_vias
from .netclass import mark_outer_only, net_props, pcb_net_props, reference_ground, width_classes
from .pours import plan_pours
from .power import plan_power_regions, power_needs, power_tree, width_capacity_ma
from .routing import engine_params
from .spec import DesignSpec
from .stackup import routing_stack


def decoupling_widths(spec, pads, props, placement):
    """只给已配对的电容与同网顶层供电脚计算短引线宽度，保留主干和显式线宽。"""
    from ..fab import profile
    from .bypass import decoupling_intent
    from .netclass import ipc2221_width

    if not spec.stackup_name:
        return {}
    targets, candidates, _ = decoupling_intent(spec, placement)
    limits = {}
    pin_limits = {}
    minimum = profile(spec.copper_layers)["drc"]["trackMin"]["1oz"] / .0254
    lands = {f"{ref}.{p['num']}": p for ref, component in pads.items() for p in component["pads"]}
    for cap, (target, _, _) in targets.items():
        if cap not in candidates or target not in lands:
            continue
        start = candidates[cap]["power"]
        if start not in lands or lands[start].get("layer", 1) != 1 or lands[start].get("tht"):
            continue
        net = lands[target]["net"]
        if net != lands[start]["net"] or net not in props:
            continue
        rail = props[net]
        if rail["kind"] != "power" or rail["currentMa"] <= 0 or "widthMil" in spec.net_props.get(rail["specNet"], {}):
            continue
        # 同一封装同一电源只量一次，短支路按整轨电流做外层热校核。
        ref = target.split(".")[0]
        if (ref, net) not in pin_limits:
            floor = max(10.0, minimum, 1.5 * ipc2221_width(rail["currentMa"]))
            pin_limits[ref, net] = dense_spoke_widths(
                {ref: pads[ref]}, net, floor_mil=floor, ceiling_mil=rail["widthMil"])
        if target in pin_limits[ref, net]:
            limits[frozenset((start, target))] = pin_limits[ref, net][target]
    return limits


def plan_routing(spec: DesignSpec, pads: dict, board_mil: tuple[float, float], route_style: str,
                 signal_width: float | None = None, make_ground: bool = True,
                 existing_lines: list[dict] | None = None, existing_vias: list[dict] | None = None,
                 slots: list[dict] | None = None, *, placement: dict | None = None) -> dict:
    """pads：位号 → {pads: [{num, x, y, w, h, rot, net}]}，坐标以板框左下角为原点。
    make_ground：新建地过孔（原位重布时地过孔已存在，传 False，并把已有地走线 / 过孔作为 existing_* 障碍）。
    slots：封装里的槽孔 / 定位孔（design/slots.py，与 pads 同一坐标系），直连、地过孔、缝合过孔都避开。"""
    stack = routing_stack(spec.copper_layers, spec.stackup_name)
    ground = reference_ground(spec)
    if stack["groundPlanes"] and ground is None:
        raise ValueError("四层及以上的板子需要明确的主参考地：使用唯一的地网络，或在多个地网络中将板级参考地命名为 GND")
    props = net_props(spec, signal_width)
    pprops = pcb_net_props(spec, pads, props)
    from .critical import priorities
    priority = priorities(spec)
    mark_outer_only(pprops, stack)
    pairs = plan_pairs(spec, pads, stack, ground)
    pair_widths = {n: pair["widthMil"] for pair in pairs for n in (pair["positive"], pair["negative"])}
    for net, width in pair_widths.items():
        pprops[net]["widthMil"] = width
    grounds = {n for n, p in pprops.items() if p["kind"] == "ground"} | ({ground} if ground else set())
    tree = power_tree(spec)
    from .pcb_place import CONNECTOR_PREFIX
    conns = {r for r, c in pads.items() if r.upper().startswith(CONNECTOR_PREFIX) or all(p.get("tht") for p in c["pads"])}
    # 连接器的地焊盘先打地过孔（只能打在连接器外包框外、焊盘正前方那一处），电源入口的直连 / 寻路再避开它们；
    # 否则入口线会占掉这个位置，连接器地焊盘成孤岛（2026-12-07，ch340-usb3v3）
    # R10 地焊盘就近直连（贴片地焊盘 ↔ 近处通孔地焊盘），直连上的不再打过孔
    links, linked = plan_ground_links(pads, board_mil, ground, slots) if ground and make_ground else ([], set())
    link_lines = [{"x0": t["points"][i][0], "y0": t["points"][i][1], "x1": t["points"][i + 1][0], "y1": t["points"][i + 1][1],
                   "width": t["width"], "net": ground} for t in links for i in range(len(t["points"]) - 1)]
    strap_widths = spec.routing.get("groundInputStraps", {})
    for key in strap_widths:
        ref, pin = key.split(".")
        eligible = [pad for pad in pads[ref]["pads"] if str(pad["num"]) == pin and pad["net"] == ground and pad.get("layer", 1) == 1 and not pad.get("tht")]
        if len(eligible) != 1:
            raise ValueError(f"{key} 的主地静态输入在实际顶层 SMT 封装中没有唯一焊盘")
    gv_conn = (plan_ground_vias(pads, board_mil, ground, tracks=links, connectors=conns, slots=slots, only=conns, skip_pads=linked, strap_widths=strap_widths)
               if ground and make_ground else {"net": ground, "vias": [], "skipped": []})
    if gv_conn["skipped"]:
        from .direct_route import connector_ground_bonds
        bonds = connector_ground_bonds(pads,board_mil,ground,gv_conn["vias"],gv_conn["skipped"],pprops,slots,existing_lines,existing_vias)
        links.extend(bonds)
        linked.update(t["from"] for t in bonds)
        gv_conn["skipped"] = [key for key in gv_conn["skipped"] if key not in linked]
        link_lines.extend(track_segments(bonds))
    # Reserve the dense converter's short ground escapes before power and switch routes take the channels.
    from ..dc_supply import BUCK_BOOST_DC
    narrow_grounds = {p.ref: BUCK_BOOST_DC[p.lcsc] for p in spec.parts
                      if p.lcsc in BUCK_BOOST_DC and "ground_neck_mil" in BUCK_BOOST_DC[p.lcsc]}
    reserve_widths = {f"{r}.{pin}": device["ground_neck_mil"] for r, device in narrow_grounds.items()
                      for pin in device["ground"]}
    gv_power = (plan_ground_vias(pads, board_mil, ground, tracks=links, connectors=conns, slots=slots,
                                  only=set(narrow_grounds), skip_pads=linked, existing=gv_conn["vias"],
                                  strap_widths=reserve_widths)
                if narrow_grounds and ground and make_ground else {"vias": [], "skipped": []})
    early_vias = gv_conn["vias"] + gv_power["vias"]
    occupied = list(existing_lines or []) + link_lines
    occupied.extend({"x0": v["fromX"], "y0": v["fromY"], "x1": v["x"], "y1": v["y"],
                     "width": v["widthMil"], "net": ground, "layer": 1} for v in gv_power["vias"])
    used_vias = list(existing_vias or [])
    fixed_pairs, supply_pins = pair_breakouts(
        (p for p in pairs if p["router"] == "planned"), pads, pprops, ground)
    native_pairs = [p for p in pairs if p["router"]=="native"]
    pair_tracks, pair_vias = route_pairs(fixed_pairs, pads, board_mil, occupied, used_vias + [
        {**v, "net": ground} for v in early_vias], slots)
    single = {n: dict(p, priority=priority.get(p["specNet"])) for n, p in pprops.items() if n not in pair_widths}
    direct = plan_direct(pads, board_mil, single, ground, early_vias,
                         existing=occupied + track_segments(pair_tracks), existing_vias=used_vias + pair_vias,
                         trunk=tree["trunk"], slots=slots, pair_supply_pins=supply_pins,
                         bypass_widths=decoupling_widths(spec, pads, single, {} if placement is None else placement))
    direct["tracks"] = pair_tracks + direct["tracks"]
    direct["vias"] = pair_vias + direct["vias"]
    bridge_as_vias = [{"ref": "bridge", "pin": f"{v['x']},{v['y']}", "x": v["x"], "y": v["y"], "fromX": v["x"], "fromY": v["y"]}
                      for v in direct.get("vias", [])]
    # 仅在已选生产叠层时按同封装邻盘求出线宽度，用该器件相连供电轨总电流校核短引线温升。
    if ground and make_ground and spec.stackup_name:
        from .netclass import ipc2221_width
        from ..fab import profile
        limit = profile(spec.copper_layers)["drc"]["trackMin"]["1oz"] / .0254
        adjusted = {}
        for ref, component in pads.items():
            rails = {q["net"] for q in component["pads"] if q["net"] in pprops and pprops[q["net"]]["kind"] == "power"}
            if rails and all(pprops[n]["currentMa"] > 0 for n in rails):
                demand = sum(pprops[n]["currentMa"] for n in rails)
                floor = max(10.0, limit, 1.5 * ipc2221_width(demand))
                adjusted.update(dense_spoke_widths({ref:component}, ground, floor_mil=floor))
        strap_widths = {**adjusted, **strap_widths}
    gv = (plan_ground_vias(pads, board_mil, ground, tracks=direct["tracks"] + links, connectors=conns, slots=slots, skip=conns | set(narrow_grounds),
                           existing=early_vias + bridge_as_vias, skip_pads=linked, strap_widths=strap_widths)
          if ground and make_ground else {"net": ground, "vias": [], "skipped": []})
    gv = {**gv, "vias": early_vias + gv["vias"], "skipped": gv_conn["skipped"] + gv_power["skipped"] + gv["skipped"], "linked": sorted(linked),
          # 过孔尺寸总要带上：原位重布（make_ground=False）不新建地过孔，但底层桥接过孔仍按这个尺寸创建（2026-12-07 曾传成 null，桥接过孔建不出来）
          "holeMil": gv.get("holeMil") or round(VIA_HOLE, 2), "diameterMil": gv.get("diameterMil") or round(VIA_DIA, 2)}
    start_conflicts = {k: rows for phase in (gv_conn, gv_power, gv)
                       for k, rows in phase.get("startConflicts", {}).items() if k in gv["skipped"]}
    if start_conflicts:
        gv["startConflicts"] = start_conflicts
    direct["tracks"] = links + direct["tracks"]       # 地焊盘直连线随直连线一起创建
    # 泪滴（先细后粗与焊盘入口）：同一套障碍物，放不下就不加
    from .direct_route import Obstacles
    from .teardrop import plan_teardrops
    lines_all = [{"x0": t["points"][i][0], "y0": t["points"][i][1], "x1": t["points"][i + 1][0], "y1": t["points"][i + 1][1],
                  "width": t["width"], "net": t["net"]} for t in direct["tracks"] if t.get("layer", 1) == 1 for i in range(len(t["points"]) - 1)]
    td_obs = Obstacles(pads, board_mil, gv["vias"], ground, existing=(existing_lines or []) + lines_all,
                       existing_vias=(existing_vias or []) + [{"x": v["x"], "y": v["y"], "net": v["net"]} for v in direct.get("vias", [])],
                       slots=slots)
    td = plan_teardrops(direct["tracks"], pads, td_obs)
    teardrops, td_skipped = td["items"], td["skipped"]
    classes = width_classes(pprops, grounds)
    if spec.copper_layers > 2:
        from ..fab import profile
        from .netclass import ipc2221_width
        # 极速引擎在未指定 neck 时会把多层板 8 mil 信号局部缩到 3.5 mil。
        min_track = math.ceil(profile(spec.copper_layers)["drc"]["trackMin"]["1oz"] / .0254 * 10) / 10
        for c in classes:
            outer = c.get("outerOnly") or c.get("topOnly") or not stack["innerSignal"]
            oz = 1.0 if outer else stack["innerCopperOz"]
            current = max(pprops[n].get("currentMa", 0) for n in c["nets"])
            thermal = 1.5 * ipc2221_width(current, copper_oz=oz, external=outer)
            neck = max(min_track, math.ceil(max(thermal, current / 25.4) * 10) / 10)
            c["neck"] = min(c["width"], neck)
            c["widths"] = sorted({c["width"], c["neck"]}, reverse=True)
    power = power_needs(spec, pprops, pads)
    regions = plan_power_regions(power["needs"], pads, board_mil)
    pours = plan_pours(pprops, pads, board_mil, ground, regions, reference_layers=tuple(stack["groundPlanes"]))
    if pairs:
        pours["notes"].append("外层保留地铜，按最终差分铜线在同层实画局部禁铺，保护非共面微带")
    pours["notes"] = power["notes"] + pours["notes"]
    pours["thermal"] = power["thermal"]
    # 电源网络的全部焊盘都在本网络铜皮内时，由覆铜连通、引擎不布；布线后 DRC 报「未连接」再由补线引擎补上
    by_pour = sorted(n for n, r in pours["regions"].items() if "groups" not in r and not r["padsOutside"] and len(r["padsInside"]) >= 2)
    done_nets = set(direct.get("completeNets") or []) | {p[k] for p in fixed_pairs for k in ("positive","negative")}  # 只跳过已布的铜线
    engine = engine_params(route_style, sorted(grounds | set(by_pour) | done_nets), classes, stack)
    fallback = engine_params(route_style, sorted(grounds | done_nets), classes, stack) if by_pour else None
    smd_short = [min(p["w"],p["h"]) for part in pads.values() for p in part["pads"] if not p["tht"]]
    for job in (engine,fallback):
        # The editor treats a sufficiently large land as an invitation for an open via in pad.
        # Keep automatic routing outside actual SMT lands. Intentional thermal holes are planned separately.
        if job is not None and job["kind"]=="ultra" and smd_short:
            job["config"]["rules"]["viaInPadMin"] = math.ceil(max(smd_short))+1
        if job is None or not native_pairs:
            continue
        if job["kind"]!="ultra":
            raise ValueError("原生差分网络类需要支持 pairClasses 的极速引擎，请使用 chamfer45")
        classes_for_pairs = []
        definitions = []
        for pair in native_pairs:
            terminals = pair["terminalLayers"]
            if any(x is not None for x in terminals):
                raise ValueError(f"{pair['name']} 指定了端点层；用 planned 布线或由实际焊盘确定原生端点层")
            definitions.append({k:pair[k] for k in ("name","positive","negative")})
            classes_for_pairs.append({"name":pair["name"],"pairs":[pair["positive"]],"width":pair["widthMil"],
                                      "gap":pair["gapMil"],"guard":COPLANAR_CLEAR,"layers":list(pair["references"])})
        job["nativePairs"] = definitions
        job["config"]["pairClasses"] = classes_for_pairs+job["config"]["pairClasses"]
    # 电源主干瓶颈：每路电源主干上最窄的线（直连按实际线宽；交给引擎的按网络线宽）与它能承载的电流
    for n, r in tree["rails"].items():
        nets = {k for k, v in pprops.items() if (v.get("specNet") or k) == n}
        ws = [t["width"] for t in direct["tracks"] if t.get("trunk") and t["net"] in nets]
        ws += [pprops[l["net"]]["widthMil"] for l in direct["left"] if l.get("trunk") and l["net"] in nets and "widthMil" in pprops[l["net"]]]
        if ws:
            cap = width_capacity_ma(min(ws))
            r["trunkMinWidthMil"], r["trunkCapacityMa"] = min(ws), round(cap)
            if r["currentMa"] and cap < r["currentMa"]:
                tree["checks"].append({"level": "warn", "rail": n, "message": f"{n} 主干最窄 {min(ws):g} mil，约可承载 {cap:.0f} mA，小于设计电流 {r['currentMa']:.0f} mA"})
    return {"style": route_style, "signalWidthMil": signal_width, "groundNet": ground, "boardMil": list(board_mil),
            "netProps": pprops, "widthClasses": classes, "direct": direct, "groundVias": gv, "pours": pours,
            "powerByPour": by_pour, "engine": engine, "fallbackEngine": fallback, "powerTree": tree,
            "teardrops": teardrops, "teardropSkipped": td_skipped, "layerStack": stack, "differentialPairs": pairs,
            "slots": [{**sh, "c": list(sh["c"])} if sh["kind"] == "circle" else {**sh, "pts": [list(q) for q in sh["pts"]]}
                      for sh in (slots or [])]}


def power_lines(rp: dict) -> list[str]:
    """电源树的文字版：每路电源一行。"""
    out = []
    for n, r in (rp.get("powerTree") or {}).get("rails", {}).items():
        cap = f"，主干最窄 {r['trunkMinWidthMil']:g} mil ≈ {r['trunkCapacityMa']} mA" if "trunkMinWidthMil" in r else ""
        out.append(f"{n}（{r['voltage']:g} V，设计 {r['currentMa']:.0f} mA）：来源 {r['source']}，下游稳压器 {r['regulatorsFed'] or '无'}，"
                   f"负载 {r['loads']}，滤波电容 {r['caps']}{cap}")
    out += [f"⚠ {c['message']}" for c in (rp.get("powerTree") or {}).get("checks", [])]
    return out


def summarize(rp: dict) -> str:
    st = rp["direct"]["stats"]
    shapes = "、".join(f"{k} {v}" for k, v in st["byShape"].items())
    caps = [f"{n} 主干 {r['trunkMinWidthMil']:g} mil≈{r['trunkCapacityMa']} mA" for n, r in (rp.get("powerTree") or {}).get("rails", {}).items() if "trunkMinWidthMil" in r]
    warn = [c["message"] for c in (rp.get("powerTree") or {}).get("checks", [])]
    return (("电源：" + "，".join(caps) + "；" if caps else "") + ("⚠ " + "；".join(warn) + "；" if warn else "")
            + f"直连 {st['direct']}/{st['connections']}（{shapes or '无'}），交给布线引擎 {st['toEngine']}；"
            f"地过孔 {len(rp['groundVias']['vias'])}" + (f"（未能打孔 {rp['groundVias']['skipped']}）" if rp["groundVias"]["skipped"] else "")
            + (f"；地焊盘直连 {rp['groundVias']['linked']}" if rp["groundVias"].get("linked") else "")
            + (f"；底层桥接过孔 {len(rp['direct']['vias'])}" if rp["direct"].get("vias") else "")
            + teardrop_summary(rp))


def teardrop_summary(rp: dict) -> str:
    """泪滴：加了几个、按什么理由不加（写进摘要，便于核对「什么时候加」）。"""
    items, skipped = rp.get("teardrops") or [], rp.get("teardropSkipped") or {}
    if not items and not skipped:
        return ""
    kinds = {}
    for t in items:
        kinds[t["kind"]] = kinds.get(t["kind"], 0) + 1
    return ("；泪滴 " + ("、".join(f"{k} {v}" for k, v in kinds.items()) or "0")
            + ("（不加：" + "、".join(f"{k} {v}" for k, v in skipped.items()) + "）" if skipped else ""))


def load_footprints(path, pcb_source=None) -> tuple[dict, str]:
    """读器件封装焊盘：tests/fixtures/*.footprints.json，或运行目录里的 steps/NN_pcb_prepare.json。"""
    import json
    from pathlib import Path
    path = Path(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    source_parts = {}
    if "output" in d:  # 运行步骤文件
        if d.get("name") == "pcb_prepare" and path.parent.name == "steps":
            snapshot = path.parent.parent / "spec.json"
            if snapshot.is_file():
                source_parts = {p["ref"]: p["lcsc"] for p in json.loads(snapshot.read_text(encoding="utf-8"))["parts"]}
        d = d["output"]
    fps = {r: {"primitiveId": v.get("primitiveId"), **{k:v[k] for k in ("body", "layer", "lcsc") if k in v},
               **({"sourceLcsc":source_parts[r]} if r in source_parts else {}),
               "pads": [{**{k: p.get(k) for k in ("num", "dx", "dy", "rot", "w", "h", "net", "tht")},
                                                              **{k:p[k] for k in ("layer","shape") if k in p}}
                                                              for p in v["pads"]]} for r, v in d["footprints"].items()}
    if pcb_source is not None:
        from .assembly import saved_bodies
        from .spec import SpecError
        run = Path(path).parent.parent
        report = run/"report.json"
        if not report.is_file():
            raise SpecError(["--pcb-source 需要同一运行的 steps/*_pcb_prepare.json 与 report.json"])
        doc = json.loads(report.read_text(encoding="utf-8"))
        uuid = doc.get("ids",{}).get("pcbUuid")
        if not uuid:
            raise SpecError(["运行记录中没有 PCB UUID"])
        frames = saved_bodies(pcb_source, d["footprints"], uuid)
        for ref, body in frames.items():
            fps[ref]["body"] = body
    return fps, d["rotation"]


def footprint_mismatches(spec: DesignSpec, fps: dict) -> list[str]:
    """料号和位号分别核对。换料后焊盘号可以完全相同，外形却不同。"""
    errors = []
    for part in spec.parts:
        if part.ref not in fps:
            continue
        fp = fps[part.ref]
        for key, source in (("lcsc", "封装读回"), ("sourceLcsc", "来源规格")):
            value = fp.get(key)
            if value and value != part.lcsc:
                errors.append(f"{part.ref} {source} {value}，当前规格 {part.lcsc}，请重新读取实际封装和外形")
                break
    return errors


def spec_footprints(spec: DesignSpec, fps: dict) -> dict:
    """复用封装几何。连接关系取本次规格；端点集合相同的编辑器局部网络可保留原标识。"""
    from collections import defaultdict
    from .spec import SpecError

    pins = spec.pins_by_ref()
    errors = footprint_mismatches(spec, fps)
    if set(fps) != set(pins):
        errors.append(f"规格与封装读回位号不同：{sorted(set(fps) ^ set(pins))}；重新读取封装后再比较布局。")
    if errors:
        raise SpecError(errors)
    previous = defaultdict(set)
    for ref, part in fps.items():
        missing = pins[ref].keys() - {str(p["num"]) for p in part["pads"]}
        if missing:
            raise SpecError([f"{ref} 缺少与规格对应的实际焊盘 {sorted(missing)}"])
        for pad in part["pads"]:
            name = pad["net"]
            if name:
                previous[name].add(f"{ref}.{pad['num']}")
    aliases = {frozenset(ends): n for n, ends in previous.items()
               if n.startswith("$") and n not in spec.nets}
    names = {net: aliases.get(frozenset(ends), net) for net, ends in spec.nets.items()}
    result = {}
    for ref, part in fps.items():
        pads = []
        for pad in part["pads"]:
            net = pins[ref].get(str(pad["num"]))
            # 未联网焊盘沿用该封装源的空值格式，原来的带网焊盘明确置空。
            value = names[net] if net is not None else (None if pad["net"] is None else "")
            pads.append({**pad, "net": value})
        result[ref] = {**part, "pads": pads}
    return result


def offline_layout(spec: DesignSpec, fps: dict, direction: str):
    """用同一份实际封装和规格计算位置、绝对焊盘与排布检查。"""
    from .pcb_place import MIL, check_pcb, pads_from_plan, plan_pcb
    fps = spec_footprints(spec, fps)
    pplan = plan_pcb(spec, fps, (spec.board_mm[0] * MIL, spec.board_mm[1] * MIL), direction)
    pads = pads_from_plan(fps, pplan)
    board = tuple(pplan["boardMil"])
    chk = check_pcb(pads, board, spec, pplan)
    return pplan, pads, chk


def plan_offline(spec: DesignSpec, fps: dict, direction: str, route_style: str = "chamfer45",
                 signal_width: float | None = 8.0) -> dict:
    """不连接编辑器，从规格与封装焊盘算出排布与完整布线计划。同样的输入得到同样的输出（golden 测试即比对此结果）。"""
    pplan, pads, chk = offline_layout(spec, fps, direction)
    board = tuple(pplan["boardMil"])
    rp = plan_routing(spec, pads, board, route_style, signal_width, placement=pplan)
    stack = {"layerStack": rp["layerStack"]} if spec.copper_layers > 2 else {}
    return {**stack, "placement": {k: pplan[k] for k in ("placements", "decapPairs", "main", "notes", "boardMil")},
            "rules": [{k: r[k] for k in (("id", "rule", "ok") if r["ok"] else ("id", "rule", "ok", "detail"))} for r in chk["rules"]],
            "routing": {k: rp[k] for k in ("style", "signalWidthMil", "groundNet", "widthClasses", "direct", "groundVias",
                                           "powerByPour", "engine", "fallbackEngine")},
            "pours": rp["pours"], "pads": pads}


def render_routing_md(rp: dict, result: dict | None = None, kept: dict | None = None) -> str:
    """布线结果的文字版，给无图像能力的模型与人工审查。result：编辑器脚本 pcb_route 的返回。"""
    d = rp["direct"]
    stack = rp["layerStack"]
    stack_lines = []
    layer_number = {layer: i for i, layer in enumerate(stack["copper"], 1)}
    if stack["groundPlanes"]:
        roles = [f"L{i} {'参考地' if layer in stack['groundPlanes'] else '信号 / 电源走线'}"
                 for i, layer in enumerate(stack["copper"], 1)]
        stack_lines = [" / ".join(roles),
                       (f"板厂参考叠层 {stack['fabReference']}，下单时按实际厚度核对。" if stack.get("fabReference")
                        else "没有收录板厂公开的标准叠层，下单时与板厂确认叠层与铜厚。"), ""]
    lines = [f"# 布线结果（风格 {rp['style']}，信号线宽 {rp['signalWidthMil']} mil）", "", *stack_lines,
             f"直连 {d['stats']['direct']}/{d['stats']['connections']} 条：" + "、".join(f"{k} {v}" for k, v in d["stats"]["byShape"].items())
             + f"；交给布线引擎 {d['stats']['toEngine']} 条。", "",
             "## 固定脚本直连（R1–R6）", "", "| 网络 | 从 | 到 | 形状 | 线宽 mil | 长度 mm |", "| --- | --- | --- | --- | --- | --- |"]
    for t in d["tracks"]:
        net = t["net"] if not t["net"].startswith("$") else f"{t['net']}（本地网络）"
        lines.append(f"| {net} | {t['from']} | {t['to']} | {t['shape']} | {t['width']:g} | {t['lengthMil'] * 0.0254:.2f} |")
    lines += ["", "## 交给布线引擎的连接", "", "| 网络 | 从 | 到 | 长度 mm | 原因 |", "| --- | --- | --- | --- | --- |"]
    by_pour = set(rp.get("powerByPour") or [])
    lines += [f"| {l['net']} | {l['from']} | {l['to']} | {l['lengthMm']} | {l['reason']}" + ("；由电源覆铜连通，引擎不布" if l["net"] in by_pour else "") + " |"
              for l in d["left"]] or ["| — | | | | |"]
    lines += ["", "## 电源树（从电源侧开始）", ""] + [f"- {x}" for x in power_lines(rp)]
    lines += ["", "## 线宽", "", "| 线宽 mil | 网络 |", "| --- | --- |"]
    lines += [f"| {c['width']:g}{'（只走外层）' if c.get('outerOnly') else ''} | {', '.join(c['nets'])} |" for c in rp["widthClasses"]]
    if any(c.get("outerOnly") for c in rp["widthClasses"]):
        lines.append(f"\n只走外层：按线宽放在内层（成品铜约 {stack.get('innerCopperOz'):g} oz、IPC-2221 内层系数减半）承载不了该网络电流。")
    lines += ["", "## 铺铜与地", ""]
    lines += [f"- {q['net']} / L{layer_number[q['layer']]}：{q['role']}，区域 {[round(v * 0.0254, 1) for v in q['rect']]} mm" for q in rp["pours"]["pours"]]
    lines += [f"- {n}" for n in rp["pours"]["notes"]]
    gv = rp["groundVias"]
    lines.append(f"- 地焊盘过孔 {len(gv['vias'])} 个" + (f"，未能打孔 {gv['skipped']}" if gv.get("skipped") else ""))
    if rp.get("powerByPour"):
        lines.append(f"- 电源 {rp['powerByPour']} 先由覆铜连通，引擎不布；"
                     + ("" if result is None else ("DRC 无未连接" if result.get("powerByPour") else "覆铜未连通，已由补线引擎补上")))
    if result is not None:
        st = result.get("stats") or {}
        lines += ["", "## 执行结果", "",
                  f"- 引擎状态 {(result.get('status') or {}).get('state')}；横竖走线占比 {st.get('orthoRatio')}；信号过孔 {st.get('vias')}",
                  f"- 每块覆铜铺出的铜皮块数：" + "、".join(f"{f['net']}/L{f['layer']} {f.get('fillCount')}" for f in result.get("fills", []))]
        if "shape" in result:
            shape = result["shape"]
            lines.append(f"- 短台阶 {shape['found']} 处，合并 {shape['rewritten']} 处，待复核 {len(shape['remaining'])} 处")
            if shape["remaining"]:
                lines.append(f"- 待复核原因为{shape['reason']}")
                for q in shape["remaining"]:
                    lines.append(f"  - {q['net']} / L{layer_number[q['layer']]}，{q['segments']} 段，{q['startMil']} 至 {q['endMil']} mil")
    if kept is not None:
        lines.append(f"- 直连线段保留 {kept['kept']}/{kept['segments']}" + (f"，缺失 {kept['missing']}" if kept["missing"] else ""))
    return "\n".join(lines) + "\n"
