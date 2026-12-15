"""地网络处理：顶 / 底层整板铺地，贴片地焊盘就近打过孔接到地平面，地网络不参与布线。

只有需要单点（星形）连接的情况才用走线连地：例如混合信号电路的 AGND / DGND 分开、在稳压器回流点或
采样电阻处单点相连；没有地平面的单面板。参考：
- JLCPCB 星形接地指南 https://jlcpcb.com/blog/understanding-star-grounding-pcb-design-ultimate-guide
- Altium：模数地是否用星形单点连接 https://resources.altium.com/p/how-to-use-a-star-point-for-analog-ground-digital-ground-connection
- Cadence：多颗混合信号芯片时用单一地平面 https://resources.system-analysis.cadence.com/blog/msa2021-how-to-use-a-star-grounding-method-and-why-you-dont-need-it
因此默认：主地网络（规格中第一个地网络）铺铜 + 过孔；其他地网络（如 AGND）仍按信号布线，由规格决定单点连接位置。
单位 mil。
"""
from __future__ import annotations

import math

from .clearance import TRACK_CLEAR
from .slots import SLOT_CLEAR, slot_box


def _slot_dist(p, sh) -> float:
    """点到槽孔边缘的距离（圆按圆，多边形按外接框，偏保守）。"""
    if sh["kind"] == "circle":
        return math.dist(p, sh["c"]) - sh["r"]
    b = slot_box(sh)
    return math.hypot(max(b[0] - p[0], 0, p[0] - b[2]), max(b[1] - p[1], 0, p[1] - b[3]))

VIA_HOLE = 0.3 / 0.0254      # 孔径 0.3 mm
VIA_DIA = 0.6 / 0.0254       # 外径 0.6 mm
from .clearance import VIA_CLEAR as CLEAR   # 与其他焊盘的最小间距（统一取自 clearance.py）
TRACK = 0.3 / 0.0254         # 焊盘到过孔的短线宽 0.3 mm


def _pad_box(p: dict) -> tuple[float, float, float, float]:
    w, h = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
    return p["x"] - w / 2, p["y"] - h / 2, p["x"] + w / 2, p["y"] + h / 2


def _pt_seg(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _seg_dist(a, b, c, d) -> float:
    cr = lambda o, p, q: (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    if cr(c, d, a) * cr(c, d, b) < 0 and cr(a, b, c) * cr(a, b, d) < 0:
        return 0.0
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def validate_input_straps(spec) -> list[str]:
    """Only a named static configuration input can use its own short ground conductor."""
    import re
    from ..fab import profile
    from .netclass import reference_ground
    from .stackup import OUTER_COPPER_MM
    entries = spec.routing["groundInputStraps"]
    if not isinstance(entries, dict):
        return ["pcb.routing.groundInputStraps 须为引脚到线宽 mil 的映射"]
    if not entries:
        return []
    fab = profile(spec.copper_layers)
    if spec.stackup_name is None:
        return ["groundInputStraps 需要指定有外层铜厚资料的 board.stackup"]
    top = fab["stackups"][spec.stackup_name]["layers"][0]
    if top[1] != OUTER_COPPER_MM:
        return [f"groundInputStraps 尚无 {top[1]} mm 外层铜的局部线宽规则"]
    ground = reference_ground(spec)
    ground_pins = spec.nets.get(ground, [])
    # 这些名称对应常见的配置、地址、选择或测试输入。通用 VSS/散热盘不是逻辑输入。
    static_name = r"(?:TEST(?:EN|MODE)?|BOOT(?:SEL|MODE)?[0-9]*|CFG[0-9A-Z_]*|ADDR[0-9]*|A[0-3]|MODE[0-9]*|STRAP[0-9]*|SEL[0-9]*|EN(?:ABLE)?[0-9]*)"
    issues = []
    for pin, width in entries.items():
        ref, dot, number = pin.partition(".")
        name = spec.pin_names.get(ref, {}).get(number,"").upper()
        if pin not in ground_pins or not dot or re.fullmatch(static_name, name) is None:
            issues.append(f"{pin} ({name}) 需要是有手册脚名、接主参考地的静态配置输入")
        if type(width) not in (int,float) or not math.isfinite(width) or not (fab["drc"]["trackMin"]["1oz"] <= width*0.0254 and width <= round(TRACK,2)):
            issues.append(f"{pin} 的 groundInputStraps 线宽须满足 {spec.stackup_name} 的 1 oz 工艺下限及默认短线宽度")
    return issues


def _spoke_box_distance(a, b, rect) -> float:
    """Exact segment distance to the pad or mechanical-slot bounding rectangle."""
    x0, y0, x1, y1 = rect
    if a[0] != b[0] and a[1] != b[1]:
        if any(x0 <= x <= x1 and y0 <= y <= y1 for x,y in (a,b)):
            return 0.0
        corners = ((x0,y0),(x1,y0),(x1,y1),(x0,y1))
        return min(_seg_dist(a,b,c,corners[(i+1)%4]) for i,c in enumerate(corners))
    dx = max(x0 - max(a[0], b[0]), min(a[0], b[0]) - x1, 0)
    dy = max(y0 - max(a[1], b[1]), min(a[1], b[1]) - y1, 0)
    return math.hypot(dx, dy)


def dense_spoke_widths(pads, net, *, floor_mil, ceiling_mil=round(TRACK, 2)):
    """按同封装盘心到异网焊盘的距离求引线允许宽度。仅适配细间距多脚 SMT 的短引线。"""
    widths = {}
    for ref, component in pads.items():
        lands = component["pads"]
        if len(lands) < 8:
            continue
        obstacles = [_pad_box(p) for p in lands if p["net"] != net]
        if not obstacles:
            continue
        for pad in lands:
            if pad["net"] != net or pad.get("tht") or pad.get("layer", 1) != 1:
                continue
            start = pad["x"], pad["y"]
            radius = min(_spoke_box_distance(start, start, rect) for rect in obstacles) - TRACK_CLEAR
            # 原生引线端点按 0.01 mil 取整。保留取整余量，以 0.1 mil 向下量化。
            width = math.floor((radius * 2 - .02) * 10) / 10
            if floor_mil <= width < ceiling_mil:
                widths[f"{ref}.{pad['num']}"] = width
    return widths



def plan_ground_vias(pads: dict, board_mil: tuple[float, float], net: str, edge_keepout: float = 0.5 / 0.0254,
                     tracks: list[dict] | None = None, connectors: set[str] | None = None, slots: list[dict] | None = None,
                     only: set[str] | None = None, skip: set[str] | None = None, existing: list[dict] | None = None,
                     skip_pads: set[str] | None = None, strap_widths: dict | None = None) -> dict:
    """pads: 位号 → {x, y, pads: [{num, x, y, w, h, rot, net}]}（读回的绝对坐标）。
    tracks：已规划的直连走线（direct_route），过孔与焊盘到过孔的短线都要避开。
    connectors：连接器位号。连接器本体下常有开槽、外壳脚（如 Type-C），过孔不打进其焊盘外接框，
    地焊盘的过孔朝离开连接器本体的方向（板内）打。
    only / skip：只处理 / 跳过这些位号（连接器的地焊盘先打，见 route_plan）；existing：已打的地过孔，避开它们。
    返回 {vias: [{ref, pin, x, y, fromX, fromY}], skipped: [...]}。通孔焊盘本身连通两层，不需要过孔。"""
    segs = [((t["points"][i][0], t["points"][i][1]), (t["points"][i + 1][0], t["points"][i + 1][1]), t["width"] / 2)
            for t in tracks or [] if t["net"] != net for i in range(len(t["points"]) - 1)]
    boxes = [(_pad_box(p), f"{r}.{p['num']}") for r, c in pads.items() for p in c["pads"]]
    widths = {} if strap_widths is None else strap_widths
    foreign_pads = [_pad_box(p) for c in pads.values() for p in c["pads"] if p["net"] != net]
    connectors = connectors or set()
    hulls = {r: (min(_pad_box(p)[0] for p in pads[r]["pads"]), min(_pad_box(p)[1] for p in pads[r]["pads"]),
                 max(_pad_box(p)[2] for p in pads[r]["pads"]), max(_pad_box(p)[3] for p in pads[r]["pads"]))
             for r in connectors if r in pads}
    vias, skipped, start_conflicts = [], [], {}
    w, h = board_mil
    r_via = VIA_DIA / 2
    prior = list(existing or [])
    for v in prior:   # 已打的过孔及其引线也是障碍
        boxes.append(((v["x"] - r_via - CLEAR, v["y"] - r_via - CLEAR, v["x"] + r_via + CLEAR, v["y"] + r_via + CLEAR), f"via@{v['ref']}.{v['pin']}"))
        segs.append(((v["fromX"], v["fromY"]), (v["x"], v["y"]), v.get("widthMil", TRACK) / 2))
    for ref, c in pads.items():
        if (only is not None and ref not in only) or (skip and ref in skip):
            continue
        for p in c["pads"]:
            if p["net"] != net or p.get("tht") or f"{ref}.{p['num']}" in (skip_pads or ()):   # 已直连到通孔地焊盘的不打（R10）
                continue
            key = f"{ref}.{p['num']}"
            width = widths.get(key, round(TRACK, 2))
            box = _pad_box(p)
            # 方向取水平或竖直。多引脚芯片（≥8 焊盘）向内打到芯片本体下方，不挡相邻引脚向外的出线；
            # 两脚器件和连接器向外打。
            ox, oy = p["x"] - c["x"], p["y"] - c["y"]
            bw, bh = box[2] - box[0], box[3] - box[1]
            cx_, cy_ = (sum(q["x"] for q in c["pads"]) / len(c["pads"]) - c.get("x", 0), sum(q["y"] for q in c["pads"]) / len(c["pads"]) - c.get("y", 0))
            if ref in connectors:  # 连接器：沿焊盘长边、背离连接器焊盘中心（朝板内）
                bw, bh = box[2] - box[0], box[3] - box[1]
                axis = (1, 0) if bw >= bh else (0, 1)
                rel = (p["x"] - c.get("x", 0) - cx_) * axis[0] + (p["y"] - c.get("y", 0) - cy_) * axis[1]
                first = (axis[0] * (1 if rel >= 0 else -1), axis[1] * (1 if rel >= 0 else -1))
            elif len(c["pads"]) >= 8:
                axis = (1, 0) if bw >= bh else (0, 1)          # 沿焊盘长边
                sign = -1 if (ox * axis[0] + oy * axis[1]) > 0 else 1  # 朝向芯片中心
                first = (axis[0] * sign, axis[1] * sign)
            else:
                first = (1 if ox > 0 else -1, 0) if abs(ox) >= abs(oy) else (0, 1 if oy > 0 else -1)
            dirs = [first] + [d for d in ((1, 0), (-1, 0), (0, 1), (0, -1)) if d != first]
            # The circular via may fit between two diagonal neighbours when every
            # orthogonal exit intersects a foreign pad. Use the same clearance rules.
            diagonal = 1 / math.sqrt(2)
            dirs.extend((sx*diagonal,sy*diagonal) for sx,sy in ((1,1),(1,-1),(-1,1),(-1,-1)))
            done = False
            for dx, dy in dirs:
                ax = (box[2] - box[0]) / 2 * abs(dx) + (box[3] - box[1]) / 2 * abs(dy)
                offsets = [0, 10, 20, 40]
                # 卡座接点可能在固定片外包框深处。按直线出口到外框的实际距离定位，仍检查整条引线、槽孔和孔边。
                if ref in hulls and (dx == 0 or dy == 0):
                    hx0, hy0, hx1, hy1 = hulls[ref]
                    edge = {(1,0):hx1-p["x"], (-1,0):p["x"]-hx0,
                            (0,1):hy1-p["y"], (0,-1):p["y"]-hy0}[dx,dy]
                    distance = edge + CLEAR + r_via + .02
                    if edge - ax > 40 and distance <= 6 / .0254:
                        offsets.append(edge - ax + .02)
                for offset in offsets:
                    extra = CLEAR + r_via + offset
                    vx, vy = p["x"] + dx * (ax + extra), p["y"] + dy * (ax + extra)
                    if offset > 40:
                        vx, vy = round(vx, 2), round(vy, 2)
                    vb = (vx - r_via - CLEAR, vy - r_via - CLEAR, vx + r_via + CLEAR, vy + r_via + CLEAR)
                    if vb[0] < edge_keepout or vb[1] < edge_keepout or vb[2] > w - edge_keepout or vb[3] > h - edge_keepout:
                        continue
                    hit = [n for b, n in boxes if n != f"{ref}.{p['num']}" and b[0] < vb[2] and vb[0] < b[2] and b[1] < vb[3] and vb[1] < b[3]]
                    hit += [f"via@{v['ref']}.{v['pin']}" for v in vias + prior if math.hypot(v["x"] - vx, v["y"] - vy) < VIA_DIA + CLEAR]
                    hit += [f"hull@{r}" for r, hb in hulls.items() if hb[0] < vb[2] and vb[0] < hb[2] and hb[1] < vb[3] and vb[1] < hb[3]]
                    hit += [f"slot@{sh.get('ref', '')}" for sh in slots or [] if _slot_dist((vx, vy), sh) < r_via + SLOT_CLEAR]
                    hit += ["track" for a, b, hw in segs
                            if _pt_seg((vx, vy), a, b) < r_via + CLEAR + hw or _seg_dist((p["x"], p["y"]), (vx, vy), a, b) < width / 2 + CLEAR + hw]
                    if hit:
                        continue
                    # 过孔位置有空间时，仍须核对连接焊盘与过孔的整条铜线。
                    start, end = (p["x"], p["y"]), (round(vx, 2), round(vy, 2))
                    half = width / 2
                    if any(_spoke_box_distance(start, end, b) < half + TRACK_CLEAR for b in foreign_pads):
                        continue
                    if any((_pt_seg(sh["c"], start, end) - sh["r"] if sh["kind"] == "circle"
                            else _spoke_box_distance(start, end, slot_box(sh))) < half + SLOT_CLEAR
                           for sh in slots or []):
                        continue
                    vias.append({"ref": ref, "pin": p["num"], "x": round(vx, 2), "y": round(vy, 2),
                                 "fromX": p["x"], "fromY": p["y"]})
                    if key in widths:
                        vias[-1]["widthMil"] = width
                    boxes.append((vb, f"via@{ref}.{p['num']}"))
                    done = True
                    break
                if done:
                    break
            if not done:
                skipped.append(key)
                # 单看同一封装。若从盘心起线即碰相邻异网焊盘的余量，整体移动、换出线方向都无效。
                at = (p["x"], p["y"])
                for other in c["pads"]:
                    if other["net"] == net:
                        continue
                    gap = _spoke_box_distance(at, at, _pad_box(other)) - width/2
                    if gap < TRACK_CLEAR:
                        start_conflicts.setdefault(key, []).append(dict(
                            neighbor=f"{ref}.{other['num']}", gapMil=round(gap, 4),
                            requiredMil=TRACK_CLEAR, widthMil=width))
    return {"net": net, "vias": vias, "skipped": skipped,
            **({"startConflicts": start_conflicts} if start_conflicts else {}),
            "holeMil": round(VIA_HOLE, 2), "diameterMil": round(VIA_DIA, 2),
            "trackMil": round(TRACK, 2)}


def retained_pad_contacts(pads, lines, ground):
    """Same-layer ground trace ends coinciding with named foreign SMD pad centers in native coordinates."""
    centers = {}
    for ref, part in pads.items():
        for pad in part["pads"]:
            if (pad["net"] and pad["net"] != ground and not pad["tht"]
                    and pad.get("shape") in {"RECT","ROUND","ELLIPSE","OVAL","OBLONG"}):
                key = (pad["layer"],pad["x"],pad["y"])
                centers.setdefault(key,[]).append((f"{ref}.{pad['num']}",pad["net"]))
    found = []
    for line in lines:
        if line["net"] != ground:
            continue
        for x,y in {(line["x0"],line["y0"]),(line["x1"],line["y1"])}:
            for pad,net in centers.get((line["layer"],x,y),[]):
                found.append({"line":line["id"],"pad":pad,"net":net,"layer":line["layer"],"x":x,"y":y})
    return found
