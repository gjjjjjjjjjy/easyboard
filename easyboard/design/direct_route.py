"""固定布线脚本 · 第一段：直连。单位 mil。

规则（2026-12-06 与用户确定）：
  R0 电源侧优先：电源主干（来源连接器 → 输入电容 → 稳压器 → 输出电容）最先布；稳压器同网络的两脚按焊盘宽度相连
     （≤ 40 mil），不成为电流瓶颈；其次其余电源连接，最后信号。
  R1 电气上相关、排布时靠在一起的器件（去耦电容—芯片电源脚、限流电阻—LED、上拉 / 下拉电阻—芯片引脚、
     滤波电容—稳压器）优先由本脚本直连，不交给布线引擎。
  R2 两焊盘中心在同一水平线或竖直线上：走一条直线。
     两焊盘近似对齐（一方中心的水平 / 竖直线穿过另一方焊盘铜皮）也算直线，线在另一焊盘铜皮内结束。
  R3 不能横平竖直直连时走 45° 夹角，候选形状：45° 斜线、直—斜、斜—直、直—斜—直、倒角 L（横—45°—竖 / 竖—45°—横）。
     斜段长于 DIAG_LIMIT 的形状不用（用户要求「直线加拐角」，避免整段长斜线；偏差大时自然选倒角 L），
     其余选拐角最少的，再选最短的，最后按上面的顺序。
  R4 每段都做间距检查：与其他网络的焊盘、地过孔及其短线、已布的其他网络走线 ≥ CLEAR（另加线宽一半），
     离板边 ≥ EDGE；不通过换下一种形状，全部不通过的连接留给布线引擎。
  R5 主地网络不布线（整板铺铜 + 过孔，见 ground.py）。线宽按网络线宽；短连接（≤ NECK_LEN）进入比线宽窄的焊盘时，
     整段收窄到焊盘宽度，但不低于信号线下限。
  R6 只直连短连接：直线 ≤ MAX_STRAIGHT，夹角 ≤ MAX_ANGLED（电源主干与电源入口不受夹角上限，见 R7）。先布全部直线，再布夹角，各自按长度从短到长；
     每个网络的连接取最小生成树，横竖对齐的焊盘对权重 × ALIGN_BONUS，使生成树优先选能走直线的连接。
  R7 电源入口：电源网络上一端是连接器引脚的连接（如 USB-C 的两组 VBUS 到输入电容 / 排针）与电源主干一样最先布，
     夹角形状也按 MAX_STRAIGHT 尝试，能否直连由 R4 的间距检查决定，不因长度让给引擎。
     原因（2026-12-07 实测，ch340-usb3v3）：VBUS 两条入口因超过 8 mm 交给引擎，引擎为了经底层连通两组 VBUS，
     在 VBUS 焊盘里落过孔，离相邻 GND 焊盘 5.7 mil（规则 6 mil）；它还看不到封装里的定位孔，走线压进槽孔。
     连接器附近空间紧、障碍多，正是引擎最容易硬塞出错的地方，所以入口由本脚本按规则布。
     连接器一端先沿焊盘长边朝板内（背离连接器焊盘中心）出线，越过焊盘端头后再按 R2 / R3 连向对端；出线长度按
     STUB_STEPS 依次尝试。直接从焊盘中心横竖出发会擦到相邻焊盘（USB-C 的 VBUS 与 GND 焊盘只隔约 8 mil）。
  R8 形状与出线都连不上的电源主干 / 电源入口，用网格寻路（design/maze.py，A*，只走横竖与拐角处的短 45°）在同一套障碍物上找路，
     复核通过才用；仍找不到才交给引擎，并在 left 里写明被什么挡住。终点可以是对方那一组已连通的同网络焊盘或走线（就近接入）；
     出线先细后粗：起止焊盘附近（NECK_ZONE）按焊盘短边收窄（不低于信号线下限），离开引脚区恢复网络线宽。
  R9 连接器上同网络、被其他引脚隔开的电源脚（USB-C 的两组 VBUS）：顶层被中间引脚的出线（CC、D±）隔断，不可能不交叉地连通，
     所以各沿出线方向出一小段、在出线走廊里打过孔（离焊盘端头、地过孔、CC 线都留间距），底层一条直线（或倒角 L）连起来。
     过孔由本脚本定位，不让引擎在焊盘里落孔（2026-12-07，ch340-usb3v3）。
  R4 的障碍物包括封装里的槽孔 / 定位孔（design/slots.py 从封装源码读出并换算到板坐标），铜到槽孔 ≥ SLOT_CLEAR。
顺序：先电源、后信号——电源网络的全部连接布完再布信号（用户要求，2026-12-07）。
直连之后，剩余连接交给编辑器布线引擎（保留已有走线），按所选风格完成；脚本已把全部焊盘连通的网络不交给引擎（completeNets）。
同样的焊盘坐标得到同样的走线，与调用它的模型无关。
"""
from __future__ import annotations

import math
import re

from .slots import SLOT_CLEAR, slot_box

MM = 1 / 0.0254
from .clearance import EDGE_CLEAR as EDGE, SIGNAL_FLOOR as _FLOOR, TRACK_CLEAR as CLEAR   # 间距统一取自 clearance.py
TOL = 0.5                   # 视为对齐的坐标差
MAX_STRAIGHT = 20 * MM
MAX_ANGLED = 8 * MM
NECK_LEN = 5 * MM
CHAMFER = 20.0              # 倒角 L 的 45° 段在每个轴上的长度上限
DIAG_LIMIT = 1.0 * MM       # 斜段超过 1 mm 视为「长斜线」，不用
ALIGN_BONUS = 0.7
TRUNK_SAME_REF_MAX = 40.0    # 稳压器同网络两脚相连的线宽上限（约 1 A）
SAME_REF_MAX = 3 * MM       # 同一器件两引脚之间只直连 3 mm 以内的（芯片角上的相邻电源脚）
SIGNAL_FLOOR = _FLOOR
MAX_ENTRY = MAX_STRAIGHT        # 电源主干与电源入口的夹角形状长度上限（R7）
NECK_MIN_DROP = 2.0          # 先细后粗：至少收窄这么多（mil）才分段
STUB_STEPS = (0.0, 20.0, 40.0, 80.0, 120.0)   # 连接器出线越过焊盘端头之后再延伸的长度（mil），依次尝试
CONNECTOR = re.compile(r"^(J|H|P|CN|CON|USB)\d", re.I)
VIA_DIA = 0.6 * MM
TRACK_GROUND = 0.3 * MM


# ---------------------------------------------------------------- 几何 ----

def _pt_seg(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _cross(o, a, b) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def seg_seg(a, b, c, d) -> float:
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if d1 * d2 < 0 and d3 * d4 < 0:
        return 0.0
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def seg_rect(a, b, r) -> float:
    x0, y0, x1, y1 = r
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return 0.0
    cs = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return min(seg_seg(a, b, cs[i], cs[(i + 1) % 4]) for i in range(4))


def pad_box(p: dict) -> tuple[float, float, float, float]:
    w, h = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
    return p["x"] - w / 2, p["y"] - h / 2, p["x"] + w / 2, p["y"] + h / 2


def _sign(v: float) -> int:
    return 1 if v > 0 else -1


def shapes(a: tuple, b: tuple, box_a: tuple | None = None, box_b: tuple | None = None, width: float = 0) -> list[tuple[str, list[tuple]]]:
    """从 a 到 b 的候选形状（只含横、竖、45° 段），按 R2 / R3 的顺序。
    给出焊盘外框时，两焊盘近似对齐（一方中心的水平 / 竖直线穿过另一方焊盘铜皮）也算直线：线从该焊盘中心出发，
    在另一焊盘的铜皮内结束，避免为几 mil 的偏差走一个小折线。"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    adx, ady = abs(dx), abs(dy)
    if adx <= TOL or ady <= TOL:
        return [("直线", [a, b])]
    sx, sy = _sign(dx), _sign(dy)
    out = []
    if box_a and box_b:
        hw = width / 2
        if adx >= ady:  # 横向：a 的水平线穿过 b 的铜皮，或 b 的水平线穿过 a 的铜皮
            if box_b[1] + hw <= a[1] <= box_b[3] - hw:
                out.append(("直线", [a, (b[0], a[1])]))
            if box_a[1] + hw <= b[1] <= box_a[3] - hw:
                out.append(("直线", [(a[0], b[1]), b]))
        else:
            if box_b[0] + hw <= a[0] <= box_b[2] - hw:
                out.append(("直线", [a, (a[0], b[1])]))
            if box_a[0] + hw <= b[0] <= box_a[2] - hw:
                out.append(("直线", [(b[0], a[1]), b]))
    if abs(adx - ady) <= TOL:
        out.append(("45° 斜线", [a, b]))
    else:
        if adx > ady:  # 主轴为横
            s = adx - ady
            out += [("直—斜", [a, (a[0] + sx * s, a[1]), b]),
                    ("斜—直", [a, (a[0] + sx * ady, b[1]), b]),
                    ("直—斜—直", [a, (a[0] + sx * s / 2, a[1]), (b[0] - sx * s / 2, b[1]), b])]
        else:
            s = ady - adx
            out += [("直—斜", [a, (a[0], a[1] + sy * s), b]),
                    ("斜—直", [a, (b[0], a[1] + sy * adx), b]),
                    ("直—斜—直", [a, (a[0], a[1] + sy * s / 2), (b[0], b[1] - sy * s / 2), b])]
        # 把垂直于主轴的偏移分到两个端点，可从两端以 45° 接入焊盘。
        end_offset = min(adx, ady) / 2
        if end_offset * math.sqrt(2) >= max(width, SIGNAL_FLOOR):
            out.append(("斜—直—斜", [a, (a[0] + sx * end_offset, a[1] + sy * end_offset),
                                      (b[0] - sx * end_offset, b[1] - sy * end_offset), b]))
    c = min(CHAMFER, adx, ady)
    out += [("倒角 L", [a, (b[0] - sx * c, a[1]), (b[0], a[1] + sy * c), b]),
            ("倒角 L", [a, (a[0], b[1] - sy * c), (a[0] + sx * c, b[1]), b])]
    clean = []
    for name, pts in out:
        q = [pts[0]] + [p for i, p in enumerate(pts[1:], 1) if math.dist(p, pts[i - 1]) > 1e-6]
        clean.append((name, [(round(x, 3), round(y, 3)) for x, y in q]))
    return clean


def _diag(pts: list) -> float:
    """最长 45° 段的长度。"""
    return max((math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)
                if abs(pts[i][0] - pts[i + 1][0]) > TOL and abs(pts[i][1] - pts[i + 1][1]) > TOL), default=0.0)


def _turn_exceeds_45(a, b, c) -> bool:
    ax, ay = b[0] - a[0], b[1] - a[1]
    bx, by = c[0] - b[0], c[1] - b[1]
    # 坐标取到 0.001 mil，容许圆整造成的 45° 微小偏差。
    return ax * bx + ay * by < 0.706 * math.hypot(ax, ay) * math.hypot(bx, by)


def _bends(pts: list) -> int:
    return max(0, len(pts) - 2)


def _length(pts: list) -> float:
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def _diagonal_pad_exits(points: list, width: float) -> int:
    """统计至少一倍线宽的 45° 焊盘出入线，单条直线只计两个实际端点。"""
    return sum(
        math.dist(a, b) >= width and abs(abs(a[0] - b[0]) - abs(a[1] - b[1])) <= TOL
        for a, b in ((points[0], points[1]), (points[-1], points[-2]))
    )


# ---------------------------------------------------------------- 规划 ----

class Obstacles:
    def __init__(self, pads: dict, board_mil: tuple[float, float], ground_vias: list[dict], ground_net: str | None,
                 via_dia: float = VIA_DIA, ground_track: float = TRACK_GROUND, existing: list[dict] | None = None,
                 existing_vias: list[dict] | None = None, slots: list[dict] | None = None):
        self.w, self.h = board_mil
        self.slots = list(slots or [])
        self.pad_refs = {(pad_box(p), p["net"]): f"{ref}.{p['num']}" for ref,comp in pads.items() for p in comp["pads"] if "num" in p}
        self.pads = sorted((pad_box(p), p["net"]) for c in pads.values() for p in c["pads"])  # 排序：结果与读取顺序无关
        self.vias = [((v["x"], v["y"]), via_dia / 2, ground_net) for v in ground_vias]
        self.vias += [((v["x"], v["y"]), (v.get("d") or via_dia) / 2, v["net"]) for v in existing_vias or []]
        self.tracks = [((v["fromX"], v["fromY"]), (v["x"], v["y"]), v.get("widthMil", ground_track) / 2, ground_net) for v in ground_vias]
        for t in existing or []:
            self.tracks.append(((t["x0"], t["y0"]), (t["x1"], t["y1"]), t["width"] / 2, t["net"]))

    def clear(self, net: str, pts: list, width: float, *, identify_pad: bool = False) -> str | None:
        """返回第一个冲突的描述；无冲突返回 None。"""
        hw = width / 2
        for p in pts:
            if p[0] < EDGE + hw or p[1] < EDGE + hw or p[0] > self.w - EDGE - hw or p[1] > self.h - EDGE - hw:
                return "离板边过近"
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            # 先排除离线段包围盒足够远的物体，再按原顺序精确计算间距。
            margin = CLEAR + hw
            x0, x1 = sorted((a[0], b[0]))
            y0, y1 = sorted((a[1], b[1]))
            x0 -= margin
            x1 += margin
            y0 -= margin
            y1 += margin
            for box, n in self.pads:
                if box[0] > x1:  # 焊盘已按左边界排序
                    break
                if box[2] < x0 or box[1] > y1 or box[3] < y0:
                    continue
                if n != net and seg_rect(a, b, box) < margin:
                    detail = self.pad_refs.get((box,n))
                    if not identify_pad or detail is None:
                        return f"靠近 {n or '无网络'} 焊盘"
                    return f"靠近 {n or '无网络'} 焊盘 {detail}，中心 ({(box[0]+box[2])/(2*MM):.2f}, {(box[1]+box[3])/(2*MM):.2f}) mm"
            for c, r, n in self.vias:
                if c[0] + r < x0 or c[0] - r > x1 or c[1] + r < y0 or c[1] - r > y1:
                    continue
                if n != net and _pt_seg(c, a, b) < CLEAR + hw + r:
                    return f"靠近 {n} 过孔"
            for c, d, hw2, n in self.tracks:
                if max(c[0], d[0]) + hw2 < x0 or min(c[0], d[0]) - hw2 > x1:
                    continue
                if max(c[1], d[1]) + hw2 < y0 or min(c[1], d[1]) - hw2 > y1:
                    continue
                if n != net and seg_seg(a, b, c, d) < CLEAR + hw + hw2:
                    return f"靠近 {n} 走线"
            for sh in self.slots:   # 槽孔 / 定位孔不属于任何网络，同网络也要避开
                if sh["kind"] == "circle":
                    if _pt_seg(sh["c"], a, b) < sh["r"] + SLOT_CLEAR + hw:
                        return f"靠近 {sh.get('ref', '')} 槽孔"
                elif seg_rect(a, b, slot_box(sh)) < SLOT_CLEAR + hw:
                    return f"靠近 {sh.get('ref', '')} 槽孔"
        return None

    def add(self, net: str, pts: list, width: float) -> None:
        for i in range(len(pts) - 1):
            self.tracks.append((pts[i], pts[i + 1], width / 2, net))


def _escape(pads: dict, ref: str, p: dict) -> tuple | None:
    """连接器焊盘的出线方向：沿焊盘长边、背离该连接器全部焊盘的中心（朝板内）。非连接器返回 None。
    返回 (单位方向, 焊盘中心到端头的距离)。"""
    if not CONNECTOR.match(ref):
        return None
    b = pad_box(p)
    bw, bh = b[2] - b[0], b[3] - b[1]
    qs = pads[ref]["pads"]
    cx, cy = sum(q["x"] for q in qs) / len(qs), sum(q["y"] for q in qs) / len(qs)
    if bw >= bh:
        return ((1.0 if p["x"] >= cx else -1.0, 0.0), bw / 2)
    return ((0.0, 1.0 if p["y"] >= cy else -1.0), bh / 2)


def _with_stub(start: tuple, esc: tuple | None, width: float, extra: float) -> tuple | None:
    """出线端点：焊盘中心沿出线方向越过端头，再留出间距与 extra。"""
    if not esc:
        return None
    (ux, uy), half = esc
    d = half + CLEAR + width / 2 + extra
    return (round(start[0] + ux * d, 3), round(start[1] + uy * d, 3))


def _edges(pads: dict, net: str, bridge: bool = False) -> list[dict]:
    """该网络的最小生成树（Kruskal），横竖对齐的焊盘对权重打折。结果与焊盘读取顺序无关。"""
    pts = sorted(((ref, p) for ref, c in pads.items() for p in c["pads"] if p["net"] == net),
                 key=lambda q: (q[0], q[1]["num"]))
    cands = []
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            (ra, pa), (rb, pb) = pts[i], pts[j]
            d = math.hypot(pb["x"] - pa["x"], pb["y"] - pa["y"])
            # 本脚本不布的边不进生成树：多焊盘器件（≥ 8）上相距超过 SAME_REF_MAX 的两脚（如 USB-C 的两组 VBUS）。
            # 否则生成树靠这条边把网络连起来，它被过滤后网络缺一条连接，只能由引擎在焊盘旁硬补（2026-12-07，ch340-usb3v3）
            if ra == rb and d > SAME_REF_MAX and len(pads[ra]["pads"]) >= 8 and not (bridge and CONNECTOR.match(ra)):
                continue                                                  # bridge：连接器同网络电源脚留给 R9 底层桥接
            ba, bb = pad_box(pa), pad_box(pb)  # 对齐：中心线穿过对方焊盘铜皮
            aligned = (bb[0] <= pa["x"] <= bb[2] or ba[0] <= pb["x"] <= ba[2] or bb[1] <= pa["y"] <= bb[3] or ba[1] <= pb["y"] <= ba[3])
            cands.append((round(d * (ALIGN_BONUS if aligned else 1), 3), i, j, d))
    parent = list(range(len(pts)))

    def find(k: int) -> int:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    out = []
    for _, i, j, d in sorted(cands):
        fi, fj = find(i), find(j)
        if fi == fj:
            continue
        parent[fi] = fj
        (ra, pa), (rb, pb) = pts[i], pts[j]
        out.append({"net": net, "from": f"{ra}.{pa['num']}", "to": f"{rb}.{pb['num']}", "a": (pa["x"], pa["y"]),
                    "b": (pb["x"], pb["y"]), "length": d, "padMin": min(min(pa["w"], pa["h"]), min(pb["w"], pb["h"])),
                    "boxA": pad_box(pa), "boxB": pad_box(pb), "escA": _escape(pads, ra, pa), "escB": _escape(pads, rb, pb),
                    "sameRef": ra == rb})
    return out


def _carries(width: float, prop: dict) -> bool:
    """收窄后的线宽仍能承载网络电流（currentMa；没写电流时不限制）。"""
    from .power import width_capacity_ma
    cur = float(prop.get("currentMa") or 0)
    return not cur or width_capacity_ma(width) >= cur


def _bridge(e: dict, w: float, obs: "Obstacles", bot: "Obstacles", floor: float, props_of=lambda e: {}):
    """R9：连接器上同网络、被其他引脚隔开的两个电源脚，各沿出线方向出一段、在出线走廊里打过孔，底层一条线把两个过孔连起来。
    过孔位置 = 焊盘端头 + 间距 + 过孔半径（+ STUB_STEPS 依次加长）；顶层出线、过孔（顶 / 底两层）与底层走线都要过间距检查。
    返回（[(顶层出线, 线宽) ×2]，底层点列，[过孔 ×2]）或 None。"""
    if not (e["escA"] and e["escB"]):
        return None
    wt = w if w <= e["padMin"] else max(floor, e["padMin"])       # 出线先细后粗：焊盘比线窄时按焊盘宽出线
    if wt < w and not _carries(wt, props_of(e)):
        wt = w                                                      # 收窄后承载不了网络电流：不收窄
    for extra in STUB_STEPS:
        va = _with_stub(e["a"], e["escA"], VIA_DIA, extra)
        vb = _with_stub(e["b"], e["escB"], VIA_DIA, extra)
        stubs = [([e["a"], va], wt), ([e["b"], vb], wt)]
        if any(obs.clear(e["net"], q, wq) is not None for q, wq in stubs):
            continue
        if any(obs.clear(e["net"], [v, v], VIA_DIA) is not None or bot.clear(e["net"], [v, v], VIA_DIA) is not None for v in (va, vb)):
            continue
        for name, pts in shapes(va, vb):
            if _diag(pts) <= DIAG_LIMIT and bot.clear(e["net"], pts, w) is None:
                return stubs, pts, [va, vb]
    return None


def _stub_candidates(e: dict, w: float, obs: "Obstacles") -> list:
    """连接器出线 + R2 / R3 形状。哪一端是连接器就从哪一端出线（两端都是时各试一次），出线长度依次加长，取第一个可行长度里最好的。"""
    for extra in STUB_STEPS:
        found = []
        for side in ("a", "b"):
            esc = e["escA"] if side == "a" else e["escB"]
            start, end = (e["a"], e["b"]) if side == "a" else (e["b"], e["a"])
            stub = _with_stub(start, esc, w, extra)
            if not stub:
                continue
            for k, (name, pts) in enumerate(shapes(stub, end)):
                if _turn_exceeds_45(start, stub, pts[1]):
                    continue
                full = [start] + pts
                if side == "b":
                    full = full[::-1]
                if _diag(full) <= DIAG_LIMIT and obs.clear(e["net"], full, w) is None:
                    found.append((_bends(full), round(_length(full), 1), k, "出线 + " + name, full))
        if found:
            return found
    return []


def plan_direct(pads: dict, board_mil: tuple[float, float], props: dict[str, dict], ground_net: str | None,
                ground_vias: list[dict] | None = None, via_dia: float = VIA_DIA, ground_track: float = TRACK_GROUND,
                existing: list[dict] | None = None, signal_floor: float = SIGNAL_FLOOR,
                existing_vias: list[dict] | None = None, trunk: set | None = None, slots: list[dict] | None = None,
                *, bypass_widths: dict | None = None, pair_supply_pins: set[str] | None = None) -> dict:
    """pads：位号 → {pads: [{num, x, y, w, h, rot, net}]}（绝对坐标）；props：以 PCB 网络名为键的属性
    （netclass.pcb_net_props 的结果，含 widthMil）。
    返回 {tracks, left, stats}。tracks 每条含 net、layer、width、points、shape、from、to。"""
    obs = Obstacles(pads, board_mil, ground_vias or [], ground_net, via_dia, ground_track, existing, existing_vias, slots)
    nets = sorted(n for n in props if n != ground_net)  # 其他地域（如 AGND）按信号布线，见 ground.py
    # 同一器件两引脚：3 mm 以内都可直连（芯片角上相邻的电源脚）；小器件（< 8 焊盘，如 SOT-223 的 VOUT 脚与散热片）
    # 能一条直线连上时也直连；多引脚芯片的引脚之间不从芯片本体下穿过
    small = {r for r, c in pads.items() if len(c["pads"]) < 8}
    power_nets = {n for n in nets if props.get(n, {}).get("kind") == "power"}
    edges = [e for n in nets for e in _edges(pads, n, bridge=n in power_nets)
             if not e["sameRef"] or e["length"] <= SAME_REF_MAX or e["from"].split(".")[0] in small
             or (e["net"] in power_nets and CONNECTOR.match(e["from"]))]
    for e in edges:   # R9：连接器上同网络、被其他引脚隔开的电源脚（如 USB-C 的两组 VBUS）
        e["bridge"] = e["sameRef"] and e["length"] > SAME_REF_MAX and bool(CONNECTOR.match(e["from"])) and e["net"] in power_nets
    tht = {r: {"pads": [p for p in c["pads"] if p.get("tht")]} for r, c in pads.items()}
    bot = Obstacles(tht, board_mil, [], ground_net, slots=slots)      # 底层：只有通孔焊盘、过孔、槽孔与底层走线
    bot.vias = list(obs.vias)
    bridge_vias: list[dict] = []
    # R0 电源侧优先：电源主干（来源 → 输入电容 → 稳压器 → 输出电容）的连接最先布，其次其余电源连接，最后信号
    trunk = {tuple(t) for t in (trunk or [])}
    for e in edges:
        a_, b_ = tuple(e["from"].split(".", 1)), tuple(e["to"].split(".", 1))
        e["trunk"] = a_ in trunk and b_ in trunk
        power = props.get(e["net"], {}).get("kind") == "power"
        e["entry"] = power and bool(CONNECTOR.match(a_[0]) or CONNECTOR.match(b_[0])) and not e["sameRef"]
        if bypass_widths and power and e["length"] <= NECK_LEN and not (e["trunk"] or e["entry"]):
            pair = frozenset((e["from"], e["to"]))
            if pair in bypass_widths and bypass_widths[pair] < e["padMin"]:
                e["bypassWidth"] = bypass_widths[pair]
        e["rank"] = 0 if (e["trunk"] or e["entry"] or e.get("bridge")) else (1 if power else 2)
    tracks, left = [], []

    def width_of(e: dict) -> float:
        w = float(props[e["net"]].get("widthMil") or signal_floor)
        if e.get("trunk") and e["sameRef"] and not e.get("bridge"):  # 稳压器同网络的两脚（如 AMS1117 的 VOUT 脚与散热片）：按焊盘宽度连，不让它成为瓶颈
            return round(max(w, min(e["padMin"], TRUNK_SAME_REF_MAX)), 2)
        if e["length"] <= NECK_LEN and e["padMin"] < w:
            neck = max(e["padMin"], min(w, signal_floor))
            # 整轨电流用于入口和公共主干；个别 MCU 供电脚的本地去耦支路不能按整板满载计。
            common_path = e["trunk"] or e["entry"]
            if "bypassWidth" in e:
                neck = e["bypassWidth"]
            if not common_path or _carries(neck,props[e["net"]]):
                w = neck
        return round(w, 2)

    done = set()
    conn_shape: dict[tuple, str] = {}
    parent: dict[str, str] = {}
    pad_of = {f"{r}.{p['num']}": p for r, c in pads.items() for p in c["pads"]}

    def find(k: str) -> str:
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    def supply_escape(e, width):
        """差分端点夹住的电源脚，仅向已接入主干的同网铜寻找短、足额的出口。"""
        a, b = e["from"], e["to"]
        if not pair_supply_pins or pair_supply_pins.isdisjoint((a, b)):
            return False
        rail = props[e["net"]]
        if rail["currentMa"] <= 0 or not _carries(width, rail):
            return False
        roots = {find(f"{ref}.{pin}") for ref, pin in trunk}
        return any(pin in pair_supply_pins and find(pin) not in roots and find(peer) in roots
                   for pin, peer in ((a, b), (b, a)))

    def group_targets(net: str, pid: str) -> list[dict]:
        """pid 所在的已连通组：组内同网络焊盘与已布走线都可以作为寻路终点（R8）。"""
        root = find(pid)
        out = [{"box": pad_box(p)} for q, p in sorted(pad_of.items()) if p["net"] == net and find(q) == root]
        for t in tracks:   # 只取顶层走线：与底层桥接线交叉并不连通
            if t["net"] == net and t.get("layer", 1) == 1 and find(t["from"]) == root:
                pts_ = t["points"]
                out += [{"seg": (tuple(pts_[i]), tuple(pts_[i + 1]), t["width"] / 2)} for i in range(len(pts_) - 1)]
        return out

    # 先晶振、高电流与供电，再处理 USB、高速候选和普通信号。每组内先直线、再夹角。
    # 已规划的差分铜线作为障碍传入。显式 topOnly 后，先完成关键网两轮，再排普通支路。
    def phase_for(e):
        priority = props[e["net"]].get("priority")
        if priority == "crystal":
            return 0
        if priority == "power":
            return 1
        if e["rank"] <= 1:
            return 2
        return 3 if priority in ("usb","highSpeed") else 4

    groups = [[e for e in edges if phase_for(e) == i] for i in range(5)]
    top_edges = [e for e in edges if props[e["net"]].get("topOnly")]
    if top_edges:
        groups = [top_edges] + [[e for e in group if not props[e["net"]].get("topOnly")] for group in groups]
    for group, phase in ((g, ph) for g in groups for ph in ("直线", "夹角")):
        # 同一优先级先接通连接器的分裂电源脚，后续分支直接以桥接铜线为接入目标。
        for e in sorted(group, key=lambda e: (e["rank"], not e["bridge"], round(e["length"], 3), e["net"], e["from"], e["to"])):
            key = (e["from"], e["to"])
            if key in done:
                continue
            w = width_of(e)
            cands = shapes(e["a"], e["b"], e["boxA"], e["boxB"], w)
            if phase == "直线":
                cands = [c for c in cands if c[0] == "直线"]
                if not cands or e["length"] > MAX_STRAIGHT:
                    continue
            elif e["bridge"]:
                got = _bridge(e, w, obs, bot, signal_floor, lambda x: props.get(x["net"], {}))
                if got:
                    stubs, bottom, vias = got
                    for q, wq in stubs:
                        obs.add(e["net"], q, wq)
                        tracks.append({"net": e["net"], "layer": 1, "width": round(wq, 2), "shape": "底层桥接（出线）", "from": e["from"],
                                       "to": e["to"], "lengthMil": round(_length(q), 1), "points": [list(pt) for pt in q],
                                       "trunk": e["trunk"], "entry": True})
                    bot.add(e["net"], bottom, w)
                    tracks.append({"net": e["net"], "layer": 2, "width": round(w, 2), "shape": "底层桥接", "from": e["from"], "to": e["to"],
                                   "lengthMil": round(_length(bottom), 1), "points": [list(pt) for pt in bottom], "trunk": e["trunk"], "entry": True})
                    for v in vias:
                        obs.vias.append((v, VIA_DIA / 2, e["net"]))
                        bot.vias.append((v, VIA_DIA / 2, e["net"]))
                        bridge_vias.append({"net": e["net"], "x": v[0], "y": v[1]})
                    done.add(key)
                    union(e["from"], e["to"])
                    conn_shape[key] = "底层桥接"
                continue
            elif (e["length"] > (MAX_ENTRY if (e["trunk"] or e["entry"]) else MAX_ANGLED)
                  or (e["sameRef"] and e["length"] > SAME_REF_MAX)):
                continue
            ok = []
            for k, (name, pts) in enumerate(cands):
                if "bypassWidth" in e and _length(pts) > NECK_LEN:
                    continue
                if _diag(pts) <= DIAG_LIMIT and obs.clear(e["net"], pts, w) is None:
                    ok.append((_bends(pts), round(_length(pts), 1), k, name, pts))
            if not ok and phase == "夹角" and e["entry"]:   # R7：连接器一端先出线，再按形状连接
                ok = _stub_candidates(e, w, obs)
            surface_signal = props[e["net"]].get("topOnly", False)
            if not ok and phase == "夹角" and supply_escape(e, w):
                surface_signal = True
            if not ok and phase == "夹角" and (e["entry"] or e["trunk"] or surface_signal):   # R8：网格寻路（design/maze.py）
                from .maze import route as maze_route
                neck = max(signal_floor, min(w, e["padMin"]))      # 出线先细后粗：引脚附近按焊盘短边收窄
                neck = neck if w - neck >= NECK_MIN_DROP else None   # 收窄不到 2 mil 不分段
                neck = neck if neck and _carries(neck, props.get(e["net"], {})) else None   # 收窄后仍要承载网络电流
                pieces = None
                ends = ((e["a"], e["from"], e["boxA"]), (e["b"], e["to"], e["boxB"]))
                for (src, src_pin, box_src), (_, dst_pin, box_dst) in (ends, ends[::-1]):
                    dst_pt = ((box_dst[0] + box_dst[2]) / 2, (box_dst[1] + box_dst[3]) / 2)  # 焊盘中心，终点集合为空时用
                    source_segments = [t["seg"][:2] for t in group_targets(e["net"], src_pin) if "seg" in t]
                    pieces = maze_route(obs, e["net"], src, dst_pt, box_dst, w, targets=group_targets(e["net"], dst_pin),
                                        neck=neck, neck_boxes=[box_src, box_dst], source_segments=source_segments)
                    length_limit = NECK_LEN if "bypassWidth" in e else MAX_ANGLED
                    if pieces and surface_signal and sum(_length(path) for path, _ in pieces) > length_limit:
                        pieces = None
                    if pieces:
                        break
                if pieces:
                    for q, wq in pieces:
                        obs.add(e["net"], q, wq)
                        tracks.append({"net": e["net"], "layer": 1, "width": round(wq, 2), "shape": "绕行" + ("（出线收窄）" if wq < w else ""),
                                       "from": e["from"], "to": e["to"], "lengthMil": round(_length(q), 1),
                                       "points": [list(pt) for pt in q], "trunk": e["trunk"], "entry": e["entry"]})
                    done.add(key)
                    union(e["from"], e["to"])
                    conn_shape[key] = "绕行"
                    continue
            if not ok:
                continue
            _, ln, _, name, pts = min(ok, key=lambda candidate: (-_diagonal_pad_exits(candidate[-1], w), candidate[:3]))
            obs.add(e["net"], pts, w)
            done.add(key)
            union(e["from"], e["to"])
            conn_shape[key] = name
            tracks.append({"net": e["net"], "layer": 1, "width": w, "shape": name, "from": e["from"], "to": e["to"],
                           "lengthMil": ln, "points": [list(p) for p in pts], "trunk": e["trunk"], "entry": e["entry"]})
    for e in edges:
        if (e["from"], e["to"]) not in done:
            first = shapes(e["a"], e["b"], e["boxA"], e["boxB"], width_of(e))[0]
            limit = MAX_STRAIGHT if first[0] == "直线" else (MAX_ENTRY if (e["trunk"] or e["entry"]) else MAX_ANGLED)
            reason = ("超出直连长度" if e["length"] > limit
                      else obs.clear(e["net"], first[1], width_of(e)) or "各形状均有冲突或斜段过长")
            left.append({"net": e["net"], "from": e["from"], "to": e["to"], "lengthMm": round(e["length"] / MM, 2), "reason": reason,
                         "trunk": e["trunk"], "entry": e["entry"]})
    # 脚本已把全部焊盘连通的网络：引擎跳过（route_plan 写入 skipNets），否则引擎可能按自己的连通判断再补一段线
    complete = []
    for n in nets:
        pids = [q for q, p in pad_of.items() if p["net"] == n]
        if len(pids) >= 2 and len({find(q) for q in pids}) == 1:
            complete.append(n)
    by_shape: dict[str, int] = {}
    for sh in conn_shape.values():
        by_shape[sh] = by_shape.get(sh, 0) + 1
    return {"tracks": tracks, "left": left, "vias": bridge_vias, "completeNets": complete,
            "stats": {"connections": len(edges), "direct": len(done), "straight": by_shape.get("直线", 0),
                      "angled": len(done) - by_shape.get("直线", 0), "byShape": by_shape, "toEngine": len(left)},
            "rules": {"clearMil": CLEAR, "edgeMil": round(EDGE, 1), "maxStraightMm": MAX_STRAIGHT / MM, "diagLimitMm": DIAG_LIMIT / MM,
                      "maxAngledMm": MAX_ANGLED / MM, "maxEntryMm": MAX_ENTRY / MM, "slotClearMil": SLOT_CLEAR,
                      "slots": len(slots or []), "neckMm": NECK_LEN / MM}}


def shift(plan: dict, dx: float, dy: float) -> dict:
    """规划在板框坐标系内完成时，写回编辑器前平移到编辑器坐标。"""
    for t in plan["tracks"]:
        t["points"] = [[round(x + dx, 3), round(y + dy, 3)] for x, y in t["points"]]
    return plan


def verify_kept(tracks: list[dict], lines: list[dict], tol: float = 0.6) -> dict:
    """核对规划的直连线段在最终 PCB 中是否仍在。布线引擎在线段中间接出 T 形分支时，编辑器会把原线段拆成几段，
    所以按「同网络、同层、共线的走线是否覆盖整段」判断。lines：编辑器读回的走线。"""
    missing, total = [], 0
    for t in tracks:
        for i in range(len(t["points"]) - 1):
            a, b = tuple(t["points"][i]), tuple(t["points"][i + 1])
            total += 1
            L = math.dist(a, b)
            ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
            spans = []
            for l in lines:
                if l["net"] != t["net"] or l["layer"] != t.get("layer", 1):
                    continue
                p, q = (l["x0"], l["y0"]), (l["x1"], l["y1"])
                if _pt_line(p, a, ux, uy) > tol or _pt_line(q, a, ux, uy) > tol:
                    continue
                tp = (p[0] - a[0]) * ux + (p[1] - a[1]) * uy
                tq = (q[0] - a[0]) * ux + (q[1] - a[1]) * uy
                spans.append((min(tp, tq), max(tp, tq)))
            reach = 0.0
            for lo, hi in sorted(spans):
                if lo > reach + tol:
                    break
                reach = max(reach, hi)
            if reach < L - tol:
                missing.append(f"{t['net']} {t['from']}→{t['to']} 第 {i + 1} 段")
    return {"segments": total, "kept": total - len(missing), "missing": missing}


def _pt_line(p, a, ux, uy) -> float:
    """点到过 a、方向 (ux, uy) 的直线的距离。"""
    return abs((p[0] - a[0]) * uy - (p[1] - a[1]) * ux)


GND_LINK_MAX = 2.0 * MM       # R10：贴片地焊盘到通孔地焊盘的中心距上限
GND_LINK_W = 20.0             # R10：直连线宽上限（mil）


def plan_ground_links(pads: dict, board_mil: tuple[float, float], ground: str, slots: list[dict] | None = None) -> tuple[list[dict], set[str]]:
    """R10 地焊盘就近直连：贴片地焊盘离某个通孔地焊盘（连通上下两层，如 USB-C 的外壳脚）不超过 GND_LINK_MAX、
    直线 / 45° / 倒角 L 能连且不碰其他网络时，直接用短线连上，这个贴片焊盘不再打地过孔（用户要求，2026-12-07：
    「gnd 和 gnd 的焊盘可以直接连接就不需要再加过孔」）。返回（走线，已直连的贴片焊盘 ID）。"""
    obs = Obstacles(pads, board_mil, [], ground, slots=slots)
    tht = sorted(((r, p) for r, c in pads.items() for p in c["pads"] if p["net"] == ground and p.get("tht")), key=lambda t: (t[0], t[1]["num"]))
    links, linked = [], set()
    for ref, c in sorted(pads.items()):
        for p in sorted(c["pads"], key=lambda q: q["num"]):
            if p["net"] != ground or p.get("tht"):
                continue
            pid = f"{ref}.{p['num']}"
            # 同一个连接器可有多个编号相同的外壳焊盘。等距时按物理坐标和尺寸选取。
            cands = sorted(((math.dist((p["x"], p["y"]), (q["x"], q["y"])), r2, q["num"], q)
                            for r2, q in tht), key=lambda c: (c[0], c[1], c[2], c[3]["x"], c[3]["y"],
                                                               c[3]["w"], c[3]["h"], c[3]["rot"]))
            for d, r2, _, q in cands:
                if d > GND_LINK_MAX or pid in linked:
                    break
                w = max(SIGNAL_FLOOR, min(GND_LINK_W, p["w"], p["h"], q["w"], q["h"]))
                for name, pts in shapes((p["x"], p["y"]), (q["x"], q["y"]), pad_box(p), pad_box(q), w):
                    if _diag(pts) <= DIAG_LIMIT and obs.clear(ground, pts, w) is None:
                        obs.add(ground, pts, w)
                        linked.add(pid)
                        links.append({"net": ground, "layer": 1, "width": round(w, 2), "shape": "地焊盘直连", "from": pid,
                                      "to": f"{r2}.{q['num']}", "lengthMil": round(_length(pts), 1), "points": [list(t) for t in pts],
                                      "trunk": False, "entry": False})
                        break
    return links, linked

def connector_ground_bonds(pads, board_mil, ground, connector_vias, skipped, props, slots, existing_lines=None, existing_vias=None):
    """同座地端没有地孔空间时，在本连接器内选取已有地孔的地焊盘。铜宽按该座全部电源预算复核。"""
    from .power import width_capacity_ma
    obs=Obstacles(pads,board_mil,connector_vias,ground,slots=slots,existing=existing_lines,existing_vias=existing_vias)
    anchors={(v["ref"],str(v["pin"])):v.get("widthMil",TRACK_GROUND) for v in connector_vias}
    out=[]
    for key in skipped:
        ref,pin=key.split(".")
        lands={str(p["num"]):p for p in pads[ref]["pads"]}
        power=[props[n].get("currentMa",0) for n in {p["net"] for p in lands.values()} if n in props and props[n]["kind"]=="power"]
        if not power or any(ma<=0 for ma in power):
            continue
        p=lands[pin];a=(p["x"],p["y"]);choices=[]
        for num,q in lands.items():
            if (ref,num) not in anchors or q["net"]!=ground:
                continue
            b=(q["x"],q["y"])
            width=min(GND_LINK_W,p["w"],p["h"],q["w"],q["h"])
            if width < SIGNAL_FLOOR or width_capacity_ma(min(width,anchors[(ref,num)])) < sum(power):
                continue
            for name,pts in shapes(a,b,pad_box(p),pad_box(q),width):
                length=_length(pts)
                if length>MAX_ANGLED or _diag(pts)>DIAG_LIMIT or any(_turn_exceeds_45(*angles) for angles in zip(pts,pts[1:],pts[2:])):
                    continue
                if obs.clear(ground,pts,width) is None:
                    choices.append((_bends(pts),length,num,name,width,pts))
        if choices:
            _,length,num,name,width,pts=min(choices)
            out.append({"net":ground,"layer":1,"width":round(width,2),"shape":"连接器地端直连","from":key,
                        "to":f"{ref}.{num}","lengthMil":round(length,1),"points":[list(pt) for pt in pts],"trunk":False,"entry":False})
    return out
