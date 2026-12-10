"""布线后的过孔：地缝合过孔（回流）与散热过孔。单位 mil。

规则（固定脚本，与调用的模型无关）：
  V1 地缝合：顶、底两层都有主地覆铜时，在两块覆铜的公共区域按 2.5 mm 网格打地过孔，把顶层地铜皮钉到底层地平面，
     缩短信号回流路径、让两层地铜一起散热。网格点须满足：离板边 ≥ 0.8 mm；不在连接器与小器件的焊盘外接框（外扩 0.3 mm）内
     （多引脚芯片本体下的空余地铜可以打，帮助芯片散热）；
     过孔外缘离其他网络铜皮（焊盘、走线、过孔）≥ 0.5 mm（保证覆铜能把过孔包住）；离已有过孔中心 ≥ 1.5 mm。
  V2 补孔与孤岛：铺铜后检查每一块顶层地铜皮。里面有地过孔 / 地焊盘、或贴着地焊盘的，算连好；
     只靠地走线连上的在铜皮内部补一个过孔（缩短回流路径），放不下就算了（已连上，报告里单列）；
     连地走线也不碰的才是孤岛（悬空铜皮）：先试补过孔（补上就接到底层地）；放不下过孔的（多是两条走线之间的窄条），
     在它的轮廓（外扩 NOPOUR_GROW）上放一块「禁止覆铜」区域再重新铺铜，把它去掉——悬空铜皮会当天线、窄条加工时易脱落。
     覆铜虽设为不保留孤岛，读回的铜皮里仍有这种窄条（2026-12-07 ch340-usb-serial：14 × 93 mil，夹在 V3 与 USB_DP 走线之间，不碰任何地铜），
     所以不依赖编辑器。禁止覆铜区按 PCB 记录图元 ID（eda.cli.remember_no_pour；按名称 NOPOUR_NAME 读回不可靠，只作补充），
     每次补孔前先删掉上次的，重新排布时也一并清掉；用户自己画的区域不动。
     判断与编辑器一致：只看过孔 / 焊盘中心会把「经地走线连上」「贴着焊盘边、焊盘中心不在外框内」的铜皮误报成孤岛。
  V3 散热：器件最大的贴片焊盘、面积 ≥ 2 mm² 且是中位数的 3 倍以上（芯片底部散热焊盘、稳压器散热片）才算散热焊盘。
     接地的在焊盘内按 1.0 mm 间距打过孔阵列到底层地（焊盘内过孔下单时需塞孔或盖油）；接电源的不打孔（底层是地），
     说明热量经顶层该网络铜皮散开。普通引脚焊盘不打焊盘内过孔（会吸锡）。
  顶层局部电源铜皮区域内不打地缝合过孔；顶层没有地覆铜时不打。
过孔尺寸与地焊盘过孔相同（0.3 / 0.6 mm）。
"""
from __future__ import annotations

import math

from .ground import CLEAR as PAD_CLEAR, TRACK, VIA_DIA, VIA_HOLE, _pad_box, _pt_seg, _seg_dist

MM = 1 / 0.0254
PITCH = 2.5 * MM
from .clearance import STITCH_EDGE as EDGE_IN   # 统一取自 clearance.py
HULL_MARGIN = 0.3 * MM
from .clearance import STITCH_CLEAR as OTHER_CLEAR
VIA_SPACING = 1.5 * MM
THERMAL_MIN_MM2 = 2.0
THERMAL_PITCH = 1.0 * MM
THERMAL_MARGIN = 0.45 * MM
R = VIA_DIA / 2
NOPOUR_GROW = 2.0             # 去孤岛的禁止覆铜区比孤岛轮廓外扩 2 mil（圆弧按弦近似，外扩保证不留碎边；孤岛与别的地铜之间隔着其他网络的铜和两倍间距，外扩碰不到）
NOPOUR_NAME = "EasyBoard 孤岛禁铺"


def _box_dist(p, b) -> float:
    dx = max(b[0] - p[0], 0, p[0] - b[2])
    dy = max(b[1] - p[1], 0, p[1] - b[3])
    return math.hypot(dx, dy)


class Copper:
    """已有铜皮（焊盘、走线、过孔），用于判断候选过孔点是否安全。"""

    def __init__(self, pads: dict, lines: list[dict], vias: list[dict], hulls: list[tuple], slots: list[dict] | None = None):
        self.slots = list(slots or [])
        self.pads = [(_pad_box(p), p["net"]) for c in pads.values() for p in c["pads"]]
        self.lines = [((l["x0"], l["y0"]), (l["x1"], l["y1"]), (l.get("width") or TRACK) / 2, l["net"]) for l in lines]
        self.vias = [((v["x"], v["y"]), (v.get("d") or VIA_DIA) / 2, v["net"]) for v in vias]
        self.hulls = hulls

    def ok(self, p, net: str, other_clear: float = OTHER_CLEAR, spacing: float = VIA_SPACING, use_hulls: bool = True, thermal: bool = False) -> bool:
        if use_hulls and any(h[0] <= p[0] <= h[2] and h[1] <= p[1] <= h[3] for h in self.hulls):
            return False
        from .ground import _slot_dist
        from .slots import SLOT_CLEAR
        if any(_slot_dist(p, sh) < R + SLOT_CLEAR for sh in self.slots):   # 槽孔 / 定位孔（不论网络）
            return False
        for b, n in self.pads:
            if thermal and n == net:
                continue
            need = R + (other_clear if n != net else PAD_CLEAR)
            if _box_dist(p, b) < need:
                return False
        for a, b, hw, n in self.lines:
            if thermal and n == net:
                continue
            need = R + hw + (other_clear if n != net else PAD_CLEAR)
            if _pt_seg(p, a, b) < need:
                return False
        for c, r, n in self.vias:
            need = ((R + r + PAD_CLEAR if thermal else spacing) if n == net else R + r + other_clear)
            if math.dist(p, c) < need:
                return False
        return True

    def add_via(self, p, net: str) -> None:
        self.vias.append((p, R, net))


def _hulls(pads: dict) -> list[tuple]:
    """不打缝合过孔的器件区域：连接器（本体下有开槽、外壳脚）与小器件（焊盘之间空间太小）。
    多引脚芯片本体下的空余地铜可以打，便于芯片散热。"""
    from .pcb_place import CONNECTOR_PREFIX
    out = []
    for ref, c in pads.items():
        conn = ref.upper().startswith(CONNECTOR_PREFIX) or any(p.get("tht") for p in c["pads"])
        if not conn and len(c["pads"]) >= 8:
            continue
        bs = [_pad_box(p) for p in c["pads"]]
        out.append((min(b[0] for b in bs) - HULL_MARGIN, min(b[1] for b in bs) - HULL_MARGIN,
                    max(b[2] for b in bs) + HULL_MARGIN, max(b[3] for b in bs) + HULL_MARGIN))
    return out


def thermal_pad(ref: str, c: dict) -> tuple[dict, float] | None:
    """器件 c 的散热焊盘：最大的贴片焊盘，面积 ≥ 2 mm² 且是中位数的 3 倍以上（≥ 3 个焊盘的器件）。返回 (焊盘, 面积 mm²)；没有返回 None。
    plan_stitching（V3）与 design/via_check.py（盘中孔核对）共用这一判定。"""
    from .pcb_place import edge_kind
    if edge_kind(ref,c) in {"connector","operator","antenna"}:
        return None  # Large mechanical lands on these parts serve mating and assembly.
    smd = [p for p in c["pads"] if not p.get("tht")]
    if len(c["pads"]) < 3 or not smd:
        return None
    areas = sorted(((_pad_box(p)[2] - _pad_box(p)[0]) * (_pad_box(p)[3] - _pad_box(p)[1]), p["num"]) for p in smd)
    big_area, big_num = areas[-1]
    median = areas[len(areas) // 2][0] if len(areas) > 1 else big_area
    if big_area / MM / MM < THERMAL_MIN_MM2 or big_area < 3 * median:
        return None
    return next(q for q in smd if q["num"] == big_num), big_area / MM / MM


def plan_stitching(pads: dict, board_mil: tuple[float, float], ground: str | None, lines: list[dict], vias: list[dict],
                   pours: list[dict], slots: list[dict] | None = None) -> dict:
    """lines / vias：布线后读回的走线与过孔（与 pads 同一坐标系）；pours：分区铺铜计划（net、layer、rect）。"""
    notes: list[str] = []
    out = {"stitch": [], "thermal": [], "notes": notes, "rules": {"pitchMm": PITCH / MM, "edgeMm": EDGE_IN / MM,
           "otherClearMm": OTHER_CLEAR / MM, "spacingMm": VIA_SPACING / MM, "thermalMinMm2": THERMAL_MIN_MM2}}
    if not ground:
        notes.append("没有地网络，不打过孔")
        return out
    cu = Copper(pads, lines, vias, _hulls(pads), slots)
    # V3 散热过孔：只给真正的散热焊盘（器件最大的焊盘、面积是中位数的 3 倍以上、≥ 2 mm²）。
    # 在地网络上：焊盘内过孔阵列到底层地；在电源网络上（如稳压器散热片）：底层是地不能打孔，只说明靠顶层该网络铜皮散热
    for ref, c in sorted(pads.items()):
        hit = thermal_pad(ref, c)
        if not hit:
            continue
        p, area = hit
        b = _pad_box(p)
        if p["net"] != ground:
            notes.append(f"{ref}.{p['num']}（{p['net']}）为散热焊盘 {area:.1f} mm²：底层是地平面，不打过孔，热量经顶层 {p['net']} 铜皮散开")
            continue
        nx = max(1, int((b[2] - b[0] - 2 * THERMAL_MARGIN) // THERMAL_PITCH) + 1)
        ny = max(1, int((b[3] - b[1] - 2 * THERMAL_MARGIN) // THERMAL_PITCH) + 1)
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        existing = sum(n == ground and b[0] <= v[0] <= b[2] and b[1] <= v[1] <= b[3] for v, _, n in cu.vias)
        before = len(out["thermal"])
        for i in range(nx):
            for j in range(ny):
                q = (round(cx + (i - (nx - 1) / 2) * THERMAL_PITCH, 2), round(cy + (j - (ny - 1) / 2) * THERMAL_PITCH, 2))
                if not cu.ok(q, ground, use_hulls=False, thermal=True):
                    continue
                out["thermal"].append({"x": q[0], "y": q[1], "pad": f"{ref}.{p['num']}"})
                cu.add_via(q, ground)
        added = len(out["thermal"]) - before
        notes.append(f"{ref}.{p['num']} 散热焊盘 {area:.1f} mm²，焊盘内地过孔保留 {existing} 个、新建 {added} 个（下单时选塞孔或盖油）")
    top = [q["rect"] for q in pours if q["net"] == ground and q["layer"] == 1]
    bottom = [q["rect"] for q in pours if q["net"] == ground and q["layer"] == 2]
    if not top or not bottom:
        notes.append("顶底未形成配对地覆铜，网格规则不打地缝合过孔")
        return out
    t, b = top[0], bottom[0]
    w, h = board_mil
    x0, y0 = max(t[0], b[0], EDGE_IN), max(t[1], b[1], EDGE_IN)
    x1, y1 = min(t[2], b[2], w - EDGE_IN), min(t[3], b[3], h - EDGE_IN)
    nx, ny = int((x1 - x0) // PITCH), int((y1 - y0) // PITCH)
    ox, oy = x0 + (x1 - x0 - nx * PITCH) / 2, y0 + (y1 - y0 - ny * PITCH) / 2
    # 顶层的局部电源铜皮区域内不打地过孔（那里顶层是电源铜，地过孔连不到顶层地，只会在电源铜上开孔）
    keep_out = [(r[0] - R - OTHER_CLEAR, r[1] - R - OTHER_CLEAR, r[2] + R + OTHER_CLEAR, r[3] + R + OTHER_CLEAR)
                for r in (q["rect"] for q in pours if q["layer"] == 1 and q["net"] != ground)]
    for j in range(ny + 1):
        for i in range(nx + 1):
            q = (round(ox + i * PITCH, 2), round(oy + j * PITCH, 2))
            if any(k[0] <= q[0] <= k[2] and k[1] <= q[1] <= k[3] for k in keep_out):
                continue
            if cu.ok(q, ground):
                out["stitch"].append({"x": q[0], "y": q[1]})
                cu.add_via(q, ground)
    notes.append(f"地缝合过孔 {len(out['stitch'])} 个（{PITCH / MM:g} mm 网格，候选 {(nx + 1) * (ny + 1)} 点）")
    return out


# ---------------------------------------------------------------- 覆铜铜皮（孤岛检查） ----

def parse_rings(complex_polygon: list, scale: float = 10.0) -> list[list[tuple]]:
    """编辑器覆铜填充的 complexPolygon：[外框, 孔, ...]，每环为 [x, y, 'L', x, y, ..., 'ARC', 角度, x, y, ...]，
    单位 10 mil。圆弧按弦近似（只用于判断点在哪块铜皮内）。返回 mil 坐标的点列。"""
    rings = []
    for ring in complex_polygon or []:
        pts, mode, buf = [], None, []
        i = 0
        while i < len(ring):
            v = ring[i]
            if isinstance(v, str):
                mode, buf = v, []
                i += 1
                continue
            buf.append(v)
            if not pts and len(buf) == 2:
                pts.append((buf[0] * scale, buf[1] * scale)); buf = []
            elif mode == "L" and len(buf) == 2:
                pts.append((buf[0] * scale, buf[1] * scale)); buf = []
            elif mode == "ARC" and len(buf) == 3:
                pts.append((buf[1] * scale, buf[2] * scale)); buf = []
            i += 1
        if len(pts) >= 3:
            rings.append(pts)
    return rings


def _inside(p, ring) -> bool:
    x, y, n, inside = p[0], p[1], len(ring), False
    for i in range(n):
        (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _ring_dist(p, ring) -> float:
    return min(_pt_seg(p, ring[i], ring[(i + 1) % len(ring)]) for i in range(len(ring)))


def ground_touch(pads: dict, lines: list[dict], ground: str, layer: int = 1) -> list[tuple]:
    """该层上的地铜（走线、焊盘），表示为「线段 + 半宽」，供孤岛判断用。焊盘按长轴线段 + 短边一半近似（圆角矩形）。"""
    out = []
    for l in lines:
        if l.get("net") == ground and l.get("layer", 1) == layer:
            out.append(((l["x0"], l["y0"]), (l["x1"], l["y1"]), (l.get("width") or 0) / 2))
    for c in pads.values():
        for q in c["pads"]:
            if q.get("net") != ground:
                continue
            w, h = q.get("w") or 0, q.get("h") or 0
            ang = math.radians(q.get("rot") or 0) + (0 if w >= h else math.pi / 2)
            half, r = abs(w - h) / 2, min(w, h) / 2
            dx, dy = math.cos(ang) * half, math.sin(ang) * half
            out.append(((q["x"] - dx, q["y"] - dy), (q["x"] + dx, q["y"] + dy), r))
    return out


def islands(fills: list[list[list[tuple]]], anchors: list[tuple], touch: list[tuple] = ()) -> list[int]:
    """fills：一层上各块铜皮的环（外框 + 孔）。anchors：地过孔与地焊盘中心。touch：同层地铜（ground_touch）。
    与编辑器判断一致（覆铜不保留孤岛，编辑器只留下碰到同网络铜的铜皮）：铜皮碰到任何一处地铜——锚点在外框内、
    地走线或地焊盘与外框接触——就算连上；都不碰的才是孤岛。只看锚点会把「经地走线连上」「贴着焊盘边、焊盘中心不在外框内」
    的铜皮误报成孤岛。返回孤岛的序号。"""
    out = []
    for k, rings in enumerate(fills):
        if not rings:
            continue
        outer = rings[0]
        if any(_inside(a, outer) for a in anchors):
            continue
        xs, ys = [p[0] for p in outer], [p[1] for p in outer]
        box = (min(xs), min(ys), max(xs), max(ys))
        hit = False
        for a, b, r in touch:
            m = r + 1.0
            if max(a[0], b[0]) + m < box[0] or min(a[0], b[0]) - m > box[2] or max(a[1], b[1]) + m < box[1] or min(a[1], b[1]) - m > box[3]:
                continue
            if _inside(a, outer) or _inside(b, outer) or \
                    min(_seg_dist(a, b, outer[i], outer[(i + 1) % len(outer)]) for i in range(len(outer))) <= m:
                hit = True
                break
        if not hit:
            out.append(k)
    return out


def island_info(rings: list[list[tuple]]) -> dict:
    """孤岛的外接框、面积、中心（mil，板框坐标），写进报告便于定位。"""
    outer = rings[0]
    xs, ys = [p[0] for p in outer], [p[1] for p in outer]
    area = abs(sum(outer[i][0] * outer[(i + 1) % len(outer)][1] - outer[(i + 1) % len(outer)][0] * outer[i][1] for i in range(len(outer)))) / 2
    return {"bbox": [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)],
            "areaMil2": round(area), "center": [round(sum(xs) / len(xs), 1), round(sum(ys) / len(ys), 1)]}


def plan_island_vias(fills: list[list[list[tuple]]], lonely: list[int], cu: Copper, ground: str, step: float = 10.0) -> tuple[list[dict], list[int]]:
    """在每块孤立铜皮内部找一个过孔位置：离铜皮边界 ≥ 过孔半径 + 4 mil、满足与其他铜皮的间距，取离铜皮中心最近的点。"""
    made, failed = [], []
    for k in lonely:
        rings = fills[k]
        outer, holes = rings[0], rings[1:]
        xs, ys = [p[0] for p in outer], [p[1] for p in outer]
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        best = None
        y = min(ys)
        while y <= max(ys):
            x = min(xs)
            while x <= max(xs):
                q = (round(x, 2), round(y, 2))
                if _inside(q, outer) and not any(_inside(q, hr) for hr in holes) and _ring_dist(q, outer) >= R + 4 \
                        and all(_ring_dist(q, hr) >= R + 4 for hr in holes) and cu.ok(q, ground, other_clear=PAD_CLEAR + 4, spacing=R * 2 + 4, use_hulls=False):
                    d = math.dist(q, (cx, cy))
                    if best is None or d < best[0]:
                        best = (d, q)
                x += step
            y += step
        if best:
            made.append({"x": best[1][0], "y": best[1][1], "island": k})
            cu.add_via(best[1], ground)
        else:
            failed.append(k)
    return made, failed


def grow(ring: list[tuple], d: float) -> list[tuple]:
    """多边形向外偏移 d（斜接，尖角处限长）。不分顺逆时针。"""
    pts = [q for i, q in enumerate(ring) if math.dist(q, ring[i - 1]) > 1e-6] or list(ring)
    n = len(pts)
    if n < 3:
        return list(ring)
    area2 = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
    sgn = 1.0 if area2 > 0 else -1.0

    def normal(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        l = math.hypot(dx, dy)
        return (sgn * dy / l, -sgn * dx / l)
    out = []
    for i in range(n):
        n1, n2 = normal(pts[i - 1], pts[i]), normal(pts[i], pts[(i + 1) % n])
        k = d / max(1.0 + n1[0] * n2[0] + n1[1] * n2[1], 0.25)
        out.append((round(pts[i][0] + k * (n1[0] + n2[0]), 3), round(pts[i][1] + k * (n1[1] + n2[1]), 3)))
    return out


def plan_islands(fills: list[list[list[tuple]]], anchors: list[tuple], pads: dict, lines: list[dict], cu: "Copper", ground: str) -> dict:
    """V2：缺地过孔的铜皮补过孔；补不进去、又不碰任何地铜的（孤岛）给出禁止覆铜区轮廓。
    返回 {need: 缺地过孔的序号, vias: 补的过孔, noPour: [轮廓], dropped: 用禁止覆铜区去掉的序号}。"""
    pad_touch, track_touch = ground_touch(pads, [], ground), ground_touch({}, lines, ground)
    need = islands(fills, anchors, pad_touch)
    made, failed = plan_island_vias(fills, need, cu, ground) if need else ([], [])
    floating = set(islands(fills, anchors, pad_touch + track_touch)) if failed else set()
    dropped = [k for k in failed if k in floating]
    return {"need": need, "vias": made, "noPour": [grow(fills[k][0], NOPOUR_GROW) for k in dropped], "dropped": dropped}


def classify_islands(fills: list[list[list[tuple]]], anchors: list[tuple], pads: dict, lines: list[dict], ground: str) -> tuple[list[int], list[int]]:
    """补孔后复查：（只经地走线连上、里面没有地过孔 / 焊盘的序号，孤岛序号）。"""
    pad_touch, track_touch = ground_touch(pads, [], ground), ground_touch({}, lines, ground)
    weak = islands(fills, anchors, pad_touch)
    floating = set(islands(fills, anchors, pad_touch + track_touch))
    return [k for k in weak if k not in floating], [k for k in weak if k in floating]
