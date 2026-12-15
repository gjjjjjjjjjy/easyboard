"""PCB 规则排布：不依赖编辑器的自动布局，按电路理解放置器件。单位 mil。

排布规则（每条在 check_pcb 中有对应检查）：
  P1 主芯片（焊盘最多的器件）放在板子中央。
  P2 板边器件放在离它所连芯片引脚最近的板边，距板边 1.5 mm（哪些算板边器件见 edge_kind）。
     连接器焊盘排平行于板边、触点朝板内；开关 / 按键、天线和按提示靠边的器件让有连接的焊盘朝板内，
     没有焊盘的一端（模块的天线端、侧拨开关的拨杆侧）朝板外。
  P3 去耦电容与芯片的 VDD/VSS 引脚对一一配对（引脚名来自手册 pinNames，缺省按网络名判断），
     紧贴该引脚对放在焊盘外侧，电源焊盘对着 VDD，地焊盘对着 VSS；电容焊盘到 VDD 焊盘 ≤ 3 mm。
  P4 信号无源器件放在所连芯片引脚外侧，连接焊盘朝向芯片；与该引脚 ≤ 6 mm。
  P5 经信号网络串在无源器件后面的器件（如 LED 接在限流电阻后）放在该器件外侧。
  P6 器件之间留 0.5 mm 间距，全部焊盘在板框内。
  P8 电源入口走廊：连接器上非地电源脚（如 USB-C 的 VBUS、排针的 5V）前方朝板内预留一条出线走廊
     （宽 = 该网络线宽，长 ENTRY_LEN，另加器件间距），其他网络的器件不放进来，保证电源入口能由直连脚本出线（见 direct_route R7）；
     同一电源网络上的器件（正对电源脚的输入电容）可以放进来，它就是入口的下一段。
     原因（2026-12-07，ch340-usb3v3）：CC 下拉电阻贴着 CC 脚摆放，挡住相邻 VBUS 的出线，VBUS 两侧只剩 34.5 mil，
     20 mil 电源线连不出去，引擎只能在 VBUS 焊盘里落过孔，DRC 报间距不足。
  P7 直连对齐：P3 / P3b / P4 / P5 放置的器件，其连接焊盘与目标焊盘放在同一水平或竖直线上（只沿外法向后退避让），
     使布线时能一条直线直连（见 direct_route.py）；放不下时才左右挪，改走 45° 夹角。
spec.pcb.placement 可逐个覆盖：{"H1": {"edge": "left"}}、{"C1": {"near": "U1.24"}}、{"U1": {"atMm": [20, 15], "rotation": 0}}。
`edge` 对任何器件都生效：写了就把它当板边器件（如要从外面看到的指示灯、带板载天线的模块）。
"""
from __future__ import annotations

import math
import re

from .netclass import net_kind
from .spec import DesignSpec, SpecError
from .stackup import USB2_OUTER_GEOMETRY

MIL = 1 / 0.0254  # 1 mm = 39.37 mil
from .clearance import TRACK_CLEAR, PART_GAP as CLEAR   # 器件外框之间（统一取自 clearance.py）
EDGE_MARGIN = 1.5 * MIL
CONNECTOR_GAP = 2.5 * MIL  # 自动板框时连接器与器件群的间距，留出布线通道
VIRTUAL_BOARD = (300 * MIL, 300 * MIL)  # 自动板框时先在大画布上排布
CONNECTOR_PREFIX = ("H", "J", "P", "CN", "CON", "USB")  # X 通常是晶振，不算连接器
# 以下按位号的整段字母前缀认定（SW1、KEY2；不按开头字母，避免 SH1 屏蔽罩、SPK1 喇叭被当成开关）
OPERATOR_PREFIX = {"SW", "S", "KEY", "BTN", "BUTTON"}   # 拨动开关、按键：要从板外拨、按。K 常指继电器，不算
ANTENNA_PREFIX = {"ANT", "AE"}                          # 天线：天线端要在板边
EDGE_LABEL = {"connector": "连接器", "operator": "开关 / 按键", "antenna": "天线", "hint": "按提示"}


def edge_kind(ref: str, fp: dict, hint: dict | None = None) -> str | None:
    """P2 要放到板边的器件及原因：connector（位号以 J / H / P / CN / CON / USB 开头，或焊盘全是通孔）、
    operator（开关、按键）、antenna（天线）、hint（规格里写了 edge 的任何器件）。其余返回 None。"""
    if hint and hint.get("role") in ("center", "interior"):
        return None
    letters = re.match(r"[A-Za-z]*", ref).group().upper()
    if letters in {"BZ","BUZ","BUZZER","SPK","LS","BT","BAT"}:
        if hint and ("edge" in hint or hint.get("role") == "edge"):
            return "hint"
        return None
    if letters in OPERATOR_PREFIX:
        return "operator"
    if letters in ANTENNA_PREFIX:
        return "antenna"
    if ref.upper().startswith(CONNECTOR_PREFIX) or all(p.get("tht") for p in fp["pads"]):
        return "connector"
    if hint and ("edge" in hint or hint.get("role") == "edge"):
        return "hint"
    return None
ALIGN_BACKOFF = 3 * MIL     # P7 对齐时沿外法向最多后退 3 mm
ENTRY_LEN = 1.5 * MIL       # P8 电源入口走廊从焊盘端头朝板内的长度
ENTRY_WIDTH = 20.0          # P8 走廊宽度下限（mil，与电源线宽下限一致）；网络线宽更宽时取线宽
CAP_GAP = 0.6 * MIL         # 滤波电容电源焊盘中心到芯片外框的距离
COMPACT_RANGE = 20 * MIL    # P9 紧凑：每组在 ±20 mm 的位移网格里找最好的位置
COMPACT_STEP = 0.5 * MIL     # 网格步长 0.5 mm
COMPACT_WIRE = MIL          # P9 代价里连线长度的权重：1 mm 连线 ≈ 1 mm² 板面积（电源连线另按两倍计，见 compact）


EDGE_NORMAL = {"left": (-1, 0), "right": (1, 0), "bottom": (0, -1), "top": (0, 1)}
EDGE_NAME = {(-1, 0): "左", (1, 0): "右", (0, -1): "下", (0, 1): "上"}


def rot_vec(x: float, y: float, r: int, direction: str) -> tuple[float, float]:
    for _ in range((r // 90) % 4):
        x, y = (-y, x) if direction != "cw" else (y, -x)
    return x, y


def rotated_pads(fp: dict, r: int, direction: str) -> list[dict]:
    out = []
    for p in fp["pads"]:
        dx, dy = rot_vec(p["dx"], p["dy"], r, direction)
        w, h = (p["w"], p["h"]) if round((p["rot"] or 0) / 90) % 2 == 0 else (p["h"], p["w"])
        if r in (90, 270):
            w, h = h, w
        out.append({**p, "dx": dx, "dy": dy, "pw": w, "ph": h})
    return out


COURTYARD = 8.0             # 器件外框 = 焊盘外接框外扩 8 mil（排布与检查共用）


def _pad_extent(p: dict) -> tuple[float, float, float, float]:
    w, h = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
    return (p["x"] - w / 2, p["y"] - h / 2, p["x"] + w / 2, p["y"] + h / 2)


def _rect_gap(a: tuple, b: tuple) -> float:
    """两矩形之间的最近距离（重叠为 0）。"""
    dx, dy = max(a[0] - b[2], b[0] - a[2], 0.0), max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def bbox(pads: list[dict], margin: float = COURTYARD) -> tuple[float, float, float, float]:
    return (min(p["dx"] - p["pw"] / 2 for p in pads) - margin, min(p["dy"] - p["ph"] / 2 for p in pads) - margin,
            max(p["dx"] + p["pw"] / 2 for p in pads) + margin, max(p["dy"] + p["ph"] / 2 for p in pads) + margin)


class Board:
    def __init__(self, w: float, h: float, nets: dict[str, set] | None = None):
        self.w, self.h = w, h
        self.limits = [0.0, 0.0, w, h]  # 自动板框中已经确定的板边，组件不能从接口的外侧绕过去
        self.rects: dict[str, tuple[float, float, float, float]] = {}
        # 预留区（P8 电源入口出线走廊）：键为「连接器.引脚」，值为（矩形，网络）。其他网络的器件不能放进来；
        # 有焊盘在同一电源网络上的器件（如正对 VBUS 脚的输入电容）可以，它本身就是入口的下一段
        self.keep: dict[str, tuple[tuple[float, float, float, float], str]] = {}
        self.nets = nets or {}

    def nearest_site(self, ref, b, x, y):
        """在板框与所有障碍边界求最近的合法坐标，按编辑器 0.1 mil 网格向外取整。"""
        left,bottom,right,top = self.limits
        obstacles = [o for k,o in self.rects.items() if k != ref]
        obstacles.extend(o for k,(o,n) in self.keep.items()
                         if not k.startswith(ref+".") and n not in self.nets.get(ref,set()))
        floor = lambda v: math.floor(v*10)/10
        ceil = lambda v: math.ceil(v*10)/10
        xs = {round(x,1),ceil(left-b[0]),floor(right-b[2])}
        for o in obstacles:
            xs.update((floor(o[0]-CLEAR-b[2]),ceil(o[2]+CLEAR-b[0])))
        best = None
        for cx in sorted(xs,key=lambda v:(abs(v-x),v)):
            if best is not None and abs(cx-x)>best[0]:
                break
            if cx+b[0]<left or cx+b[2]>right:
                continue
            ys = {round(y,1),ceil(bottom-b[1]),floor(top-b[3])}
            for o in obstacles:
                if cx+b[0] < o[2]+CLEAR and cx+b[2]+CLEAR > o[0]:
                    ys.update((floor(o[1]-CLEAR-b[3]),ceil(o[3]+CLEAR-b[1])))
            for cy in sorted(ys,key=lambda v:(abs(v-y),v)):
                cost = math.hypot(cx-x,cy-y)
                if best is not None and cost>=best[0]:
                    break
                if self.fits(ref,(cx+b[0],cy+b[1],cx+b[2],cy+b[3])):
                    best = cost,cx,cy
                    break
        if best is None:
            raise SpecError([f"{ref} 没有满足装配框、间距与走廊的位置，调整功能组或板框"])
        return best[1],best[2]

    def fits(self, ref: str, r: tuple[float, float, float, float]) -> bool:
        left, bottom, right, top = self.limits
        if r[0] < left - 1e-7 or r[1] < bottom - 1e-7 or r[2] > right + 1e-7 or r[3] > top + 1e-7:
            return False
        hit = lambda o: r[0] < o[2] + CLEAR and o[0] < r[2] + CLEAR and r[1] < o[3] + CLEAR and o[1] < r[3] + CLEAR
        mine = self.nets.get(ref, set())
        return (all(not hit(o) for k, o in self.rects.items() if k != ref)
                and all(not hit(o) for k, (o, net) in self.keep.items() if not k.startswith(ref + ".") and net not in mine))


def _edge_site(board: Board, ref: str, x: float, y: float, box: tuple, edge: str) -> tuple[float, float]:
    """在同一板边上找最靠近目标的合法位置。沿边的一维可行区间端点来自板框、器件外框和入口走廊。"""
    axis = 1 if edge in ("left", "right") else 0
    origin = (x, y)
    lo = board.limits[axis] - box[axis]
    hi = board.limits[axis + 2] - box[axis + 2]
    candidates = {lo, hi, min(hi, max(lo, origin[axis]))}
    obstacles = [r for owner, r in board.rects.items() if owner != ref]
    obstacles.extend(r for owner, (r, net) in board.keep.items()
                     if not owner.startswith(ref + ".") and net not in board.nets.get(ref, set()))
    for o in obstacles:
        # 最终坐标会按 0.1 mil 写入编辑器，端点向间隙外取整。
        candidates.add(math.floor(10 * (o[axis] - CLEAR - box[axis + 2])) / 10)
        candidates.add(math.ceil(10 * (o[axis + 2] + CLEAR - box[axis])) / 10)
    for value in sorted(candidates, key=lambda v: (abs(v - origin[axis]), v)):
        xy = [x, y]
        xy[axis] = value
        rect = tuple(b + xy[i % 2] for i, b in enumerate(box))
        if board.fits(ref, rect):
            return tuple(xy)
    raise SpecError([f"{ref} 在 {edge} 板边没有连续可用的位置，请检查固定坐标、连接器间距或板边长度。"])


def _rot_aligning(fp: dict, a: str, b: str, target: tuple[float, float], direction: str) -> int:
    """选旋转角，使焊盘 a→b 的方向与 target 方向一致。"""
    best, score = 0, -9
    for r in (0, 90, 180, 270):
        ps = {p["num"]: p for p in rotated_pads(fp, r, direction)}
        vx, vy = ps[b]["dx"] - ps[a]["dx"], ps[b]["dy"] - ps[a]["dy"]
        n = math.hypot(vx, vy) or 1
        s = (vx * target[0] + vy * target[1]) / n
        if s > score:
            best, score = r, s
    return best


def _plan_pcb_once(spec: DesignSpec, fps: dict[str, dict], board_mil: tuple[float, float], direction: str, compact_pass: bool = True) -> dict:
    spec.validate_placement_frame()
    def is_power(net):
        return net_kind(net, spec.net_props) == "power"
    def is_ground(net):
        return net_kind(net, spec.net_props) == "ground"
    hints = spec.pcb_placement
    pins = spec.pins_by_ref()
    from .netclass import net_props
    widths = net_props(spec)          # P8 走廊宽度取电源网络线宽
    auto = spec.board_auto
    board = Board(*(VIRTUAL_BOARD if auto else board_mil), nets={r: set(v.values()) for r, v in pins.items()})
    place: dict[str, dict] = {}
    notes: list[str] = []

    from .assembly import envelope
    bodies = {ref: fp["body"] for ref, fp in fps.items() if "body" in fp}

    def occupied(ref, angle, ps):
        land = bbox(ps)
        if ref not in bodies:
            return land
        return envelope(land, bodies[ref], angle, direction)

    def commit(ref: str, x: float, y: float, r: int, rule: str) -> None:
        ps = rotated_pads(fps[ref], r, direction)
        b = occupied(ref, r, ps)
        place[ref] = {"ref": ref, "primitiveId": fps[ref]["primitiveId"], "x": round(x, 1), "y": round(y, 1),
                      "rotation": r, "rule": rule}
        board.rects[ref] = (x + b[0], y + b[1], x + b[2], y + b[3])

    def try_align(ref: str, x: float, y: float, r: int, normal: tuple[float, float], rule: str) -> bool:
        """只沿外法向后退（≤ ALIGN_BACKOFF），保持连接焊盘与目标焊盘在同一水平 / 竖直线上。"""
        b = occupied(ref, r, rotated_pads(fps[ref], r, direction))
        for k in range(0, int(ALIGN_BACKOFF / 5) + 1):
            cx, cy = x + normal[0] * k * 5, y + normal[1] * k * 5
            if board.fits(ref, (cx + b[0], cy + b[1], cx + b[2], cy + b[3])):
                commit(ref, cx, cy, r, rule + "，对齐直连")
                return True
        return False

    def search(ref: str, x: float, y: float, r: int, normal: tuple[float, float], rule: str, align: bool = False) -> None:
        """从目标点出发，先沿外法向、再沿切向搜索，找到不重叠且在板内的位置。
        align：P7 直连对齐——先只沿外法向后退（≤ 2 mm），保持连接焊盘与目标焊盘在同一水平 / 竖直线上，放不下再左右挪。"""
        b = occupied(ref, r, rotated_pads(fps[ref], r, direction))
        tx, ty = -normal[1], normal[0]
        if align and try_align(ref, x, y, r, normal, rule):
            return
        if ref in bodies or not auto:
            cx,cy = board.nearest_site(ref,b,x,y)
            commit(ref,cx,cy,r,rule)
            return
        for k in range(0, 60):
            for t in (0, 1, -1, 2, -2, 3, -3):
                cx = x + normal[0] * k * 10 + tx * t * 15 * (k // 3 + 1)
                cy = y + normal[1] * k * 10 + ty * t * 15 * (k // 3 + 1)
                if board.fits(ref, (cx + b[0], cy + b[1], cx + b[2], cy + b[3])):
                    commit(ref, cx, cy, r, rule)
                    return
        raise SpecError([f"{ref} 目标区域无可用位置，调整器件组或板框"])

    refs = list(fps)
    from .critical import critical_paths
    clocks = critical_paths(spec)["clocks"]
    crystals = {c["ref"] for c in clocks}
    clock_members = crystals | {ep.split(".")[0] for c in clocks for leg in c["legs"].values() for ep in leg["loads"]}
    kind = {r: edge_kind(r, fps[r], hints.get(r)) for r in refs}
    for ref in crystals:
        hint = hints.get(ref, {})
        if "edge" not in hint and hint.get("role") != "edge":
            kind[ref] = None
    main = max(refs, key=lambda r: (hints.get(r, {}).get("role") == "center", kind[r] is None, len(fps[r]["pads"]), r))
    h = hints.get(main, {})
    mcx, mcy = board.w / 2, board.h / 2
    if "atMm" in h:
        commit(main, h["atMm"][0] * MIL, h["atMm"][1] * MIL, int(h.get("rotation", 0)), "P1 提示坐标")
        if "edge" in h:
            place[main]["edge"] = h["edge"]
    elif kind[main] is None:
        commit(main, mcx, mcy, int(h.get("rotation", 0)), "P1 板子中央")

    # P0：其余器件也可用 atMm 指定坐标（规格文档允许逐器件指定；主芯片在上面的 P1 处理）。
    # 已指定的器件不再参与自动排布，重叠仍由 check_pcb 的 P6 核对。连接器保留 edge 标记，电源出线走廊照常预留。
    for ref in refs:
        hh = hints.get(ref, {})
        if ref == main or "atMm" not in hh or ref in place:
            continue
        commit(ref, hh["atMm"][0] * MIL, hh["atMm"][1] * MIL, int(hh.get("rotation", 0)), "P0 指定坐标")
        if "edge" in hh:
            place[ref]["edge"] = hh["edge"]

    connectors = [r for r in refs if kind[r] is not None]
    for ref in connectors:
        if ref in place and "edge" not in place[ref]:
            left, bottom, right, top = board.rects[ref]
            distances = {"left": left, "bottom": bottom, "right": board.w-right, "top": board.h-top}
            place[ref]["edge"] = min(distances, key=distances.get)
    two_pad = [r for r in refs if r != main and r not in connectors and len(fps[r]["pads"]) == 2]
    from .bypass import capacitor_refs
    capacitors = capacitor_refs(spec)
    all_decaps = [r for r in two_pad if r in capacitors
                  and {net_kind(n, spec.net_props) for n in pins[r].values()} == {"power","ground"}]
    hubs = [r for r in refs if r != main and r not in connectors and r not in crystals and len(fps[r]["pads"]) >= 3]  # 次级芯片，如稳压器
    block_of = {r: name for name, rs in spec.blocks for r in rs}

    def owner_of(cap: str) -> str:
        """滤波电容的服务对象：同一功能块内、在该电源网络上有引脚的芯片优先，其次引脚最多的芯片。"""
        pnet = next(v for v in pins[cap].values() if is_power(v))
        if "near" in hints.get(cap,{}):
            target = hints[cap]["near"]
            owner, pin = target.split(".",1)
            if owner in [main] + hubs + connectors:
                if pins[owner].get(pin) != pnet:
                    raise SpecError([f"{cap}.near={target} 应为所服务的电源 {pnet} 引脚"])
                return owner
        cands = [r for r in [main] + hubs + connectors if any(v == pnet for v in pins.get(r, {}).values())]
        if not cands:
            return main
        return max(cands, key=lambda r: (block_of.get(r) == block_of.get(cap), r not in connectors,
                                         sum(v == pnet for v in pins[r].values()), r))
    services = {c: owner_of(c) for c in all_decaps}
    decaps = [c for c, owner in services.items() if owner == main]
    hub_caps = {c: owner for c, owner in services.items() if owner != main}

    def reserve_entry(ref: str, nv: tuple[int, int]) -> None:
        """P8：连接器非地电源脚前方朝板内预留出线走廊。"""
        o = place[ref]
        ix, iy = -nv[0], -nv[1]
        for q in rotated_pads(fps[ref], o["rotation"], direction):
            net = pins.get(ref, {}).get(q["num"]) or q.get("net") or ""
            if not net or is_ground(net) or not is_power(net):
                continue
            w = max(ENTRY_WIDTH, float((widths.get(net) or {}).get("widthMil") or 0))
            cx, cy = o["x"] + q["dx"], o["y"] + q["dy"]
            half_along = (q["pw"] if ix else q["ph"]) / 2
            x0, y0 = cx + ix * half_along, cy + iy * half_along
            x1, y1 = x0 + ix * ENTRY_LEN, y0 + iy * ENTRY_LEN
            if ix:
                rect = (min(x0, x1), cy - w / 2, max(x0, x1), cy + w / 2)
            else:
                rect = (cx - w / 2, min(y0, y1), cx + w / 2, max(y0, y1))
            board.keep[f"{ref}.{q['num']}"] = (rect, net)

    for ref in connectors:
        if ref in place and "edge" in place[ref]:
            reserve_entry(ref, EDGE_NORMAL[place[ref]["edge"]])

    def place_connectors() -> None:
        """P2 板边器件（连接器、开关、天线、写了 edge 的器件）：固定板框时靠最近的板边；自动板框时放在器件群对应一侧，
        最后板框按它收边。"""
        if board.rects:
            cb = (min(r[0] for r in board.rects.values()), min(r[1] for r in board.rects.values()),
                  max(r[2] for r in board.rects.values()), max(r[3] for r in board.rects.values()))
        else:
            # 全部器件靠边时，以板框中心作为第一轮布局的参照点。
            cb = (mcx, mcy, mcx, mcy)
        # 多个器件指定同侧时，板框要先为这些接口留出连续长度，再固定与之相交的两条边。
        minimum = {}
        centered = {}
        for side in EDGE_NORMAL:
            peers=[ref for ref in connectors if hints.get(ref,{}).get("edge")==side]
            if len(peers)>1:
                ext=[occupied(ref, 0, rotated_pads(fps[ref],0,direction)) for ref in peers]
                sizes={ref:max(b[2]-b[0],b[3]-b[1]) for ref,b in zip(peers,ext)}
                sequence=peers[1::2][::-1]+peers[::2]
                minimum[side]=sum(sizes.values())+(len(peers)-1)*(CLEAR+0.1)
                at=-minimum[side]/2
                for ref in sequence:
                    centered[ref]=at+sizes[ref]/2
                    at+=sizes[ref]+CLEAR+0.1
        width=max(minimum.get("top",0), minimum.get("bottom",0))
        height=max(minimum.get("left",0), minimum.get("right",0))
        for ref in connectors:
            if ref in place:
                continue
            hint = hints.get(ref, {})
            mine = set(pins[ref].values())
            placed_pads = [{"ax": place[o]["x"] + q["dx"], "ay": place[o]["y"] + q["dy"], "net": q["net"]}
                           for o in place for q in rotated_pads(fps[o], place[o]["rotation"], direction)]
            sig = [q for q in placed_pads if q["net"] in mine and not (is_ground(q["net"]) or is_power(q["net"]))]
            if not sig:  # 没有信号网络时（如电源输入口），按它的电源网络所连器件确定方向
                sig = [q for q in placed_pads if q["net"] in mine and is_power(q["net"])]
            ax = sum(p["ax"] for p in sig) / len(sig) if sig else mcx
            ay = sum(p["ay"] for p in sig) / len(sig) if sig else mcy
            score = {"left": mcx - ax, "right": ax - mcx, "bottom": mcy - ay, "top": ay - mcy}
            ranked = sorted(score, key=lambda k: (-score[k], k))
            used = {place[c]["edge"] for c in connectors if c in place and "edge" in place[c]}
            # 已有连接器占用的板边让出：取得分为正的下一条板边（例如 USB 口在下、排针改到左边），否则仍用最佳板边
            edge = hint.get("edge") or next((k for k in ranked if k not in used and score[k] > 0), ranked[0])
            if not sig and not hint.get("edge"):
                edge = next((k for k in ("left", "right", "top", "bottom") if k not in used), "left")
            nv = EDGE_NORMAL[edge]
            best = None
            orientations = [hint["rotation"]] if "rotation" in hint else (0,90,180,270)
            for r in orientations:
                ps = rotated_pads(fps[ref], r, direction)
                b = occupied(ref, r, ps)
                # 插口伸出板边的外壳保留侧向宽度和板内深度。板边定位按焊盘安全框。
                face = {"left":0, "bottom":1, "right":2, "top":3}[edge]
                b = tuple(bbox(ps)[i] if i == face else v for i,v in enumerate(b))
                along = (b[3] - b[1]) if edge in ("left", "right") else (b[2] - b[0])
                if kind[ref] == "connector":
                    # 连接器：长边贴板边；触点（贴片信号 / 电源焊盘）朝板内，其中心离板边越远越好（外壳脚、通孔脚不计）
                    contacts = [q for q in ps if not q.get("tht")] or ps
                    inward = -sum(q["dx"] * nv[0] + q["dy"] * nv[1] for q in contacts) / len(contacts)
                    key = (round(along, 1), round(inward, 1))
                else:
                    # 开关、天线、模块等：有连接的焊盘朝板内优先，没有焊盘的一端（天线端、侧拨开关的拨杆侧）朝板外
                    contacts = [q for q in ps if pins.get(ref, {}).get(q["num"])] or ps
                    inward = -sum(q["dx"] * nv[0] + q["dy"] * nv[1] for q in contacts) / len(contacts)
                    key = (round(inward, 1), round(along, 1))
                if best is None or key > best[0]:
                    best = (key, r, b)
            _, r, b = best
            if auto:
                # 连接器与器件群之间留出挂在它上面的小器件（如 CC 下拉电阻、VBUS 电容）的位置，使它们能放在连接器内侧并对齐直连
                hung = [h for h in two_pad if h not in place and
                        all(v in mine for v in pins.get(h, {}).values() if not is_ground(v))]
                room = max((max(bb[2] - bb[0], bb[3] - bb[1]) for bb in (occupied(h, 0, rotated_pads(fps[h], 0, direction)) for h in hung)), default=0)
                gap = max(CONNECTOR_GAP, room + 2 * CLEAR + 0.5 * MIL) if hung else CONNECTOR_GAP  # 小器件占用即布线通道
                x = {"left": cb[0] - gap - b[2], "right": cb[2] + gap - b[0]}.get(edge, ax - (b[0] + b[2]) / 2)
                y = {"bottom": cb[1] - gap - b[3], "top": cb[3] + gap - b[1]}.get(edge, ay - (b[1] + b[3]) / 2)
            else:
                x = {"left": EDGE_MARGIN - b[0], "right": board.w - EDGE_MARGIN - b[2]}.get(edge, min(max(ax, -b[0] + EDGE_MARGIN), board.w - b[2] - EDGE_MARGIN))
                y = {"bottom": EDGE_MARGIN - b[1], "top": board.h - EDGE_MARGIN - b[3]}.get(edge, min(max(ay, -b[1] + EDGE_MARGIN), board.h - b[3] - EDGE_MARGIN))
            face = {"left": 0, "bottom": 1, "right": 2, "top": 3}[edge]
            if auto:
                # 同侧插口共用一条板边。首个插口定义板边时，已放好的器件也要在板内。
                intended = (x, y)[face % 2] + b[face]
                if edge in used:
                    boundary = board.limits[face]
                else:
                    span = (width,height)[face%2]
                    center = (mcx,mcy)[face%2]
                    envelope = [intended] + [rect[face] for rect in board.rects.values()]
                    if span:
                        envelope.append(center + (-1 if face<2 else 1)*span/2)
                    boundary = min(envelope) if face < 2 else max(envelope)
                if face % 2:
                    y = boundary - b[face]
                else:
                    x = boundary - b[face]
                if ref in centered:
                    if face%2:
                        x=mcx+centered[ref]-(b[0]+b[2])/2
                    else:
                        y=mcy+centered[ref]-(b[1]+b[3])/2
            x, y = _edge_site(board, ref, x, y, b, edge)
            commit(ref, x, y, r, f"P2 {EDGE_LABEL[kind[ref]]}靠{edge}板边")
            board.rects[ref] = (x+b[0], y+b[1], x+b[2], y+b[3])
            if auto:
                board.limits[face] = board.rects[ref][face]
            place[ref]["edge"] = edge
            reserve_entry(ref, nv)

    if main not in place:
        # 无板内主芯片的板子用 P2 放置全部器件，再取排布结果作为主参照。
        place_connectors()
    m = place[main]
    mpads = {p["num"]: {**p, "ax": m["x"] + p["dx"], "ay": m["y"] + p["dy"]} for p in rotated_pads(fps[main], m["rotation"], direction)}
    mb = board.rects[main]
    mcx, mcy = (mb[0] + mb[2]) / 2, (mb[1] + mb[3]) / 2

    def outward(p: dict) -> tuple[float, float]:
        """焊盘位于芯片哪条边，返回该边的外法向。"""
        d = {(-1, 0): p["ax"] - mb[0], (1, 0): mb[2] - p["ax"], (0, -1): p["ay"] - mb[1], (0, 1): mb[3] - p["ay"]}
        return min(d, key=d.get)

    # 明确声明的两段差分在两只串阻处分段时，应把两只串阻当作一排端子。
    # 各自选一个最近位置会颠倒通道，或让去耦/上拉占住两脚之间的扇出空间。
    pair_orientation = {}
    series_members = set()
    for pair in spec.differential_pairs:
        sides=[]
        for net in (pair.positive,pair.negative):
            ends=[pin.rsplit(".",1) for pin in spec.nets[net]]
            owner=[num for ref,num in ends if ref==main]
            parts=[(ref,num) for ref,num in ends if ref in two_pad and re.fullmatch(r"R\d+",ref,re.I)]
            if len(owner)!=1 or len(parts)!=1: break
            ref,num=parts[0]
            if ref in place: break   # 保留机械指定的摆位
            if len(pins[ref]) != 2: break
            other,=[k for k in pins[ref] if k!=num]
            sides.append((ref,num,other,mpads[owner[0]],pins[ref][other]))
        if len(sides)!=2 or sides[0][0]==sides[1][0]:continue
        if not any((p.positive,p.negative)==(sides[0][-1],sides[1][-1]) for p in spec.differential_pairs):continue
        pp,pn=sides[0][3],sides[1][3]
        vx,vy=pp["ax"]-pn["ax"],pp["ay"]-pn["ay"];dist=math.hypot(vx,vy)
        nv=outward(pp)
        if not dist or nv!=outward(pn) or abs(vx*nv[0]+vy*nv[1])>0.1:continue
        tangent=(vx/dist,vy/dist)
        centre=((pp["ax"]+pn["ax"])/2,(pp["ay"]+pn["ay"])/2)
        rot=[_rot_aligning(fps[ref],pin,other,nv,direction) for ref,pin,other,_,_ in sides]
        boxes=[occupied(m[0], k, rotated_pads(fps[m[0]],k,direction)) for m,k in zip(sides,rot)]
        along=lambda pt,axis:pt[0]*axis[0]+pt[1]*axis[1]
        def extrem(box,axis,fn):
            return fn(along((x,y),axis) for x in (box[0],box[2]) for y in (box[1],box[3]))
        pitch=max(dist,extrem(boxes[1],tangent,max)-extrem(boxes[0],tangent,min)+CLEAR+1)
        # MCU 旁有去耦时先为同侧供电引脚保留实际允许的 3 mm 区域。
        local_power = any(is_power(p["net"]) and outward(p)==nv and
                          math.dist((p["ax"],p["ay"]),centre)<=3*MIL for p in mpads.values())
        cap_room = 3*MIL if decaps and local_power else 0
        start=cap_room+extrem(mb,nv,max)-along(centre,nv)-min(extrem(b,nv,min) for b in boxes)+CLEAR+1
        site=None
        for step in range(13):
            for shift in (0,-.5,.5,-1,1):
                coords=[tuple(centre[k]+nv[k]*(start+step*.25*MIL)+tangent[k]*(sg*pitch/2+shift*MIL) for k in (0,1)) for sg in (1,-1)]
                if all(board.fits(m[0],tuple(v+xy[i%2] for i,v in enumerate(b))) for m,b,xy in zip(sides,boxes,coords)):
                    site=coords;break
            if site is not None:break
        if site is None:
            raise SpecError([f"{pair.name} 两只串阻的共同排布空间不足，检查引脚朝向和固定器件"])
        for (ref,pin,other,pad,far),angle,xy,net in zip(sides,rot,site,(pair.positive,pair.negative)):
            series_members.add(ref)
            commit(ref,*xy,angle,f'差分串阻组 {main}.{pad["num"]}，{pair.name}')
            inner=next(q for q in rotated_pads(fps[ref],angle,direction) if q["num"]==pin)
            target=(xy[0]+inner["dx"],xy[1]+inner["dy"])
            # 工程的铜间距由 board.fits 保证；这里限定功能组到 MCU 两脚间的扇出区域。
            x,y=pad["ax"],pad["ay"]
            gap=USB2_OUTER_GEOMETRY[spec.stackup_name][0]/2
            board.keep[f'{main}.pair.{ref}']=((min(x,target[0])-gap,min(y,target[1])-gap,
                                                max(x,target[0])+gap,max(y,target[1])+gap),net)

        # 远端同一器件上的相邻两脚必须和串阻极性同序。板边位置仍服从用户的连接器锚点。
        remote = [[pin.rsplit(".",1) for pin in spec.nets[far] if pin.rsplit(".",1)[0] != ref]
                  for ref,_,_,_,far in sides]
        if all(len(row)==1 for row in remote) and remote[0][0][0]==remote[1][0][0]:
            device=remote[0][0][0]
            if device not in connectors and device not in place:
                pos,neg=(row[0][1] for row in remote)
                def along_pair(angle):
                    pads={q["num"]:q for q in rotated_pads(fps[device],angle,direction)}
                    return sum((pads[pos][key]-pads[neg][key])*axis for key,axis in zip(("dx","dy"),tangent))
                pair_orientation[device]=max((0,90,180,270),key=along_pair)

    # P3 去耦电容 ↔ VDD/VSS 引脚对
    names = spec.pin_names.get(main, {})
    power = [p for p in mpads.values() if is_power(p["net"])]
    ground = [p for p in mpads.values() if is_ground(p["net"])]
    power.sort(key=lambda p: (not names.get(p["num"], "").upper().startswith("VDD"), int(p["num"]) if p["num"].isdigit() else 999))
    pairs, used = [], set()
    for vp in power:
        gp = min((g for g in ground if g["num"] not in used), key=lambda g: math.hypot(g["ax"] - vp["ax"], g["ay"] - vp["ay"]), default=None)
        if gp and math.hypot(gp["ax"] - vp["ax"], gp["ay"] - vp["ay"]) <= 1.6 * MIL:
            used.add(gp["num"])
            pairs.append((vp, gp))
    pairs += [(vp, None) for vp in power if all(vp is not q[0] for q in pairs)]
    decap_pairs = {}
    requests = []
    near_main = {ref: hints[ref]["near"] for ref in decaps
                 if hints.get(ref, {}).get("near", "").startswith(main + ".")}
    ordered = sorted(decaps, key=lambda ref: (ref not in near_main, ref not in place, len(ref), ref))
    for ref in ordered:
        pwr = next(k for k, v in pins[ref].items() if is_power(v))
        candidates = [pair for pair in pairs if pair[0]["net"] == pins[ref][pwr]]
        if ref in near_main:
            target = near_main[ref]
            candidates = [pair for pair in candidates if f"{main}.{pair[0]['num']}" == target]
            if not candidates:
                raise SpecError([f"{ref} 的 near={target} 需要指向同电源网络上尚未配对的引脚"])
        if not candidates:
            notes.append(f"{ref} 没有可配对的电源引脚，按普通器件放置")
            continue
        vp, gp = candidates[0]
        if ref in place and ref not in near_main:
            fixed = place[ref]
            pad = next(q for q in rotated_pads(fps[ref], fixed["rotation"], direction) if q["num"] == pwr)
            point = (fixed["x"] + pad["dx"], fixed["y"] + pad["dy"])
            vp, gp = min(candidates, key=lambda pair: math.dist(point, (pair[0]["ax"], pair[0]["ay"])))
        pairs.remove((vp, gp))
        decap_pairs[ref] = {"vdd": vp["num"], "vss": gp["num"] if gp else None}
        if ref in place:
            continue
        n = outward(vp)
        gnd = next(k for k, v in pins[ref].items() if is_ground(v))
        t = ((gp["ax"] - vp["ax"], gp["ay"] - vp["ay"]) if gp else (-n[1], n[0]))
        r = _rot_aligning(fps[ref], pwr, gnd, t, direction)
        b = occupied(ref, r, rotated_pads(fps[ref], r, direction))
        half_n = -(b[0] if n[0] > 0 else b[2]) if n[0] else -(b[1] if n[1] > 0 else b[3])
        reach = (vp["pw"] if n[0] else vp["ph"]) / 2
        mx = (vp["ax"] + (gp["ax"] if gp else vp["ax"])) / 2
        my = (vp["ay"] + (gp["ay"] if gp else vp["ay"])) / 2
        ps = {p["num"]: p for p in rotated_pads(fps[ref], r, direction)}
        # 法向：紧贴引脚外侧；切向：电容电源焊盘与 VDD 引脚对齐，使两者能一条直线直连（P7）
        cx = mx + n[0] * (reach + CLEAR + abs(half_n)) if n[0] else vp["ax"] - ps[pwr]["dx"]
        cy = my + n[1] * (reach + CLEAR + abs(half_n)) if n[1] else vp["ay"] - ps[pwr]["dy"]
        requests.append((ref,cx,cy,r,n,pwr,vp["ax"],vp["ay"],
                         f"P3 去耦 {main}.{vp['num']}" + (f"/{gp['num']}" if gp else "")))

    def cap_sites(req):
        ref,cx,cy,r,n,pwr,vx,vy,rule = req
        seen=set()
        for ang in (r,(r+90)%360,(r+270)%360,(r+180)%360):
            rp=rotated_pads(fps[ref],ang,direction)
            pin=next(p for p in rp if p["num"]==pwr)
            b=occupied(ref, ang, rp)
            ox,oy=vx-pin["dx"],vy-pin["dy"]
            def permitted(x,y):
                key=(round(x,1),round(y,1),ang)
                if key in seen: return False
                seen.add(key)
                return math.hypot(key[0]-ox,key[1]-oy)<=3*MIL-0.1 and board.fits(ref,(x+b[0],y+b[1],x+b[2],y+b[3]))
            if ang==r:
                for k in range(0,int(ALIGN_BACKOFF/5)+1):
                    x,y=cx+n[0]*k*5,cy+n[1]*k*5
                    if permitted(x,y): yield x,y,ang,rule+"，对齐直连"
                for k in range(60):
                    for skew in (0,1,-1,2,-2,3,-3):
                        dx=skew*15*(k//3+1)
                        x,y=cx+n[0]*k*10-n[1]*dx,cy+n[1]*k*10+n[0]*dx
                        if permitted(x,y): yield x,y,ang,rule
            # 按焊盘走线间距采样 3 mm 可放区域。被两条走线夹住的电容常只能放在区域内部。
            if series_members:
                step=TRACK_CLEAR
                radius=math.ceil(3*MIL/step)
                offsets=sorted(((a,b) for a in range(-radius,radius+1) for b in range(-radius,radius+1)
                                if (a*a+b*b)*step*step <= (3*MIL)**2),key=lambda q:q[0]**2+q[1]**2)
                for a,off_y in offsets:
                    x,y=ox+a*step,oy+off_y*step
                    if permitted(x,y):yield x,y,ang,rule
            xs,ys={ox},{oy}
            obstacles=list(board.rects.values())+[q for q,net in board.keep.values() if net not in board.nets.get(ref,set())]
            for q in obstacles:
                xs.update((math.floor((q[0]-CLEAR-b[2])*10)/10,math.ceil((q[2]+CLEAR-b[0])*10)/10))
                ys.update((math.floor((q[1]-CLEAR-b[3])*10)/10,math.ceil((q[3]+CLEAR-b[1])*10)/10))
            for x,y in sorted(((x,y) for x in xs for y in ys),key=lambda p:(math.dist(p,(ox,oy)),p)):
                if permitted(x,y): yield x,y,ang,rule

    # 相邻供电脚的去耦位置互相制约。按实际封装和焊盘距离联合尝试，保留能给后续电容留位的组合。
    reach_by_ref = {}
    for ref, _, _, angle, _, power_pin, _, _, _ in requests:
        ps = rotated_pads(fps[ref], angle, direction)
        pwr = next(p for p in ps if p["num"] == power_pin)
        x0,y0,x1,y1 = occupied(ref, angle, ps)
        reach_by_ref[ref] = 3*MIL + math.hypot(max(abs(x0-pwr["dx"]),abs(x1-pwr["dx"])),
                                                max(abs(y0-pwr["dy"]),abs(y1-pwr["dy"])))
    def interacts(req, other):
        # 扩展实际焊盘允许的放置半径；圆域不相交时这两个电容不可能互相挡住。
        return math.dist(req[6:8], other[6:8]) <= reach_by_ref[req[0]] + reach_by_ref[other[0]] + CLEAR*math.sqrt(2)
    def assign_caps(group):
        # 在实际固定器件、走廊和焊盘约束内一次枚举所有候选。去耦之间共用同一套外框间距。
        choices={}
        for req in group:
            ref=req[0]
            bounds={ang:occupied(ref, ang, rotated_pads(fps[ref],ang,direction)) for ang in (0,90,180,270)}
            sites={}
            for x,y,a,label in cap_sites(req):
                b=bounds[a]
                rect=tuple(round(v+(x,y)[i%2],5) for i,v in enumerate(b))
                sites.setdefault(rect,(x,y,a,label))
            choices[ref]=list(sites.items())

        solution={}
        def search(domains):
            if not domains:return True
            ref=min(domains,key=lambda r:len(domains[r]))
            for a,pose in domains[ref]:
                def allowed(b):
                    return (a[2]+CLEAR<=b[0] or b[2]+CLEAR<=a[0] or
                            a[3]+CLEAR<=b[1] or b[3]+CLEAR<=a[1])
                remaining={r:[site for site in sites if allowed(site[0])] for r,sites in domains.items() if r!=ref}
                if all(remaining.values()) and search(remaining):
                    solution[ref]=pose
                    return True
            return False
        solved=search(choices)
        if solved:
            for ref in choices:commit(ref,*solution[ref])
        return solved
    remaining = requests[:]
    while remaining:
        group = [remaining.pop(0)]
        for req in group:
            neighbours = [other for other in remaining if interacts(req,other)]
            group.extend(neighbours)
            for other in neighbours:
                remaining.remove(other)
        group.sort(key=requests.index)
        if not assign_caps(group):
            raise SpecError(["去耦器件无法在距指定电源焊盘 3 mm 和器件间距条件下同时排入：" +
                             "、".join(req[0] for req in group)])

    edge_chains: set[str] = set()

    def place_clocks() -> None:
        """P10 在其他外围件前安排反馈回路。按两个芯片焊盘同时优化，保留显式位置。"""
        for group in clocks:
            owner = group["owner"]
            if owner not in place:
                continue
            origin = place[owner]
            origin_xy = (origin["x"], origin["y"])
            host = {p["num"]: (origin["x"] + p["dx"], origin["y"] + p["dy"])
                    for p in rotated_pads(fps[owner], origin["rotation"], direction)}
            sites = {}
            crystal = group["ref"]
            for leg in group["legs"].values():
                point = host[leg["host"].split(".")[1]]
                for endpoint in leg["loads"] + [leg["crystal"]]:
                    ref, number = endpoint.split(".")
                    sites.setdefault(ref, {})[number] = point
            for ref in sorted(sites, key=lambda r: (r == crystal, r)):
                if ref in place or ref in connectors or "near" in hints.get(ref, {}):
                    continue
                targets = sites[ref]
                hint = hints.get(ref, {})
                rotations = [int(hint["rotation"])] if "rotation" in hint else [0, 90, 180, 270]
                best = None
                for angle in rotations:
                    ps = rotated_pads(fps[ref], angle, direction)
                    local = {p["num"]: (p["dx"], p["dy"]) for p in ps}
                    b = occupied(ref, angle, ps)
                    center = [sum(t[i] - local[k][i] for k, t in targets.items()) / len(targets) for i in range(2)]
                    axes = []
                    for i, target in enumerate(center):
                        # 合法矩形在障碍外扩后的边界上或目标投影处取得最近位置。
                        values = {round(target, 1)}
                        for obstacle in board.rects.values():
                            values.add(math.floor((obstacle[i] - CLEAR - b[i+2] - .1)*10)/10)
                            values.add(math.ceil((obstacle[i+2] + CLEAR - b[i] + .1)*10)/10)
                        axes.append(sorted(values, key=lambda v: (abs(v-target), v)))
                    for x in axes[0]:
                        if best and abs(x-center[0]) > best[0]:
                            break
                        for y in axes[1]:
                            if best and abs(y-center[1]) > best[0]:
                                break
                            if board.fits(ref, (x+b[0], y+b[1], x+b[2], y+b[3])):
                                dist = [math.dist(t, (x+local[k][0], y+local[k][1])) for k,t in targets.items()]
                                score = (max(dist), sum(dist), math.dist(origin_xy, (x, y)), angle, x, y)
                                if best is None or score < best:
                                    best = score
                if best is None:
                    raise SpecError([f"{ref} 的振荡回路没有合法布局，请调整 {owner} 及周边器件或指定局部位置"])
                _, _, _, angle, x, y = best
                commit(ref, x, y, angle, f"P10 晶振回路 {owner}." + "/".join(k["host"].split(".")[1] for k in group["legs"].values()))

    def place_others(final: bool = False) -> list[str]:
        """P4 / P5 其余器件：沿信号网络由近到远；返回仍未放置的位号。
        final：最后一轮。没有信号网络可依附的器件（如电源指示灯）改依附它的电源网络：同功能块的器件优先，其次连接器。"""
        pending = [r for r in refs if r not in place and r not in connectors
                   and (final or r not in clock_members or "near" in hints.get(r, {}))]
        for _ in range(len(pending) + 1):
            progressed = False
            for ref in list(pending):
                hint = hints.get(ref, {})
                anchor = None
                if "near" in hint:
                    pr, pp = hint["near"].split(".", 1)
                    anchor = (pr, pp) if pr in place else None
                else:
                    for pp, net in pins.get(ref, {}).items():
                        if is_ground(net) or is_power(net):
                            continue
                        for other, opins in pins.items():
                            if other != ref and other in place:
                                hit = next((k for k, v in opins.items() if v == net), None)
                                if hit:
                                    anchor = (other, hit)
                                    break
                        if anchor:
                            break
                if not anchor and final:
                    for pp, net in pins.get(ref, {}).items():
                        if not is_power(net):
                            continue
                        cands = [o for o in place if o != ref and net in pins.get(o, {}).values()]
                        cands.sort(key=lambda o: (block_of.get(o) != block_of.get(ref), o not in connectors, o))
                        if cands:
                            anchor = (cands[0], next(k for k, v in pins[cands[0]].items() if v == net))
                            break
                if not anchor:
                    continue
                other, opin = anchor
                o = place[other]
                op = next(p for p in rotated_pads(fps[other], o["rotation"], direction) if p["num"] == opin)
                ax, ay = o["x"] + op["dx"], o["y"] + op["dy"]
                if other == main:
                    n = outward({"ax": ax, "ay": ay})
                elif "edge" in o:  # 挂在连接器上的器件放在连接器朝板内的一侧，不越过板边
                    e = EDGE_NORMAL[o["edge"]]
                    n = (-e[0], -e[1])
                else:
                    terminals = rotated_pads(fps[other], o["rotation"], direction)
                    if other in edge_chains and len(terminals) == 2 and terminals[0]["num"] != terminals[1]["num"]:
                        # 串联链从上一级的另一个焊盘经所连焊盘继续向外，板边接口的链通常向板内生长。
                        back = next(pin for pin in terminals if pin["num"] != opin)
                        n = (op["dx"] - back["dx"], op["dy"] - back["dy"])
                    else:
                        n = (ax - mcx, ay - mcy)
                    k = math.hypot(*n) or 1
                    n = (n[0] / k, n[1] / k)
                    n = max([(1, 0), (-1, 0), (0, 1), (0, -1)], key=lambda v: v[0] * n[0] + v[1] * n[1])
                mine = next((k for k, v in pins[ref].items() if v == pins[other][opin]), None)
                far = next((k for k in pins[ref] if k != mine), None)
                r = _rot_aligning(fps[ref], mine, far, n, direction) if (mine and far) else 0
                if ref in pair_orientation:
                    r=pair_orientation[ref]
                ps = {p["num"]: p for p in rotated_pads(fps[ref], r, direction)}
                gap = 1.2 * MIL
                x = ax + n[0] * gap - (ps[mine]["dx"] if mine else 0)
                y = ay + n[1] * gap - (ps[mine]["dy"] if mine else 0)
                search(ref, x, y, r, n, ("P4 靠近 " if other == main else "P5 接在 ") + f"{other}.{opin} 外侧", align=bool(mine))
                if "edge" in o or other in edge_chains:
                    edge_chains.add(ref)
                pending.remove(ref)
                progressed = True
            if not progressed:
                break
        return pending

    def place_hubs() -> None:
        """次级芯片（如稳压器）：放在与它共享网络最多的已放器件外侧，间距 3 mm；再把它的滤波电容放在对应引脚旁。"""
        for hub in hubs:
            if hub in pair_orientation and "near" in hints.get(hub, {}):
                continue
            if hub in place:
                continue
            pnets = {v for v in pins.get(hub, {}).values() if is_power(v)}
            if len(pnets) >= 2:  # 稳压器等跨两路电源的芯片：放在主芯片器件群一侧，输入朝外、输出朝主芯片，便于电源分域
                out_nets = {v for v in pnets if any(v == x for x in pins.get(main, {}).values())} or {sorted(pnets)[0]}
                in_nets = pnets - out_nets
                hint = hints.get(hub, {})
                n = {"left": (-1, 0), "right": (1, 0), "top": (0, 1), "bottom": (0, -1)}[hint.get("edge", "bottom")]
                def score(r: int) -> float:  # 输入焊盘沿外法向越远、输出焊盘越近越好
                    ps = rotated_pads(fps[hub], r, direction)
                    d = lambda nets: [q["dx"] * n[0] + q["dy"] * n[1] for q in ps if q["net"] in nets]
                    a_in, a_out = d(in_nets), d(out_nets)
                    return (sum(a_in) / len(a_in) if a_in else 0) - (sum(a_out) / len(a_out) if a_out else 0)
                r = max((0, 90, 180, 270), key=score)
                b = occupied(hub, r, rotated_pads(fps[hub], r, direction))
                cb = (min(q[0] for q in board.rects.values()), min(q[1] for q in board.rects.values()),
                      max(q[2] for q in board.rects.values()), max(q[3] for q in board.rects.values()))
                gap = 3 * MIL
                x = {(-1, 0): cb[0] - gap - b[2], (1, 0): cb[2] + gap - b[0]}.get(n, mcx - (b[0] + b[2]) / 2)
                y = {(0, -1): cb[1] - gap - b[3], (0, 1): cb[3] + gap - b[1]}.get(n, mcy - (b[1] + b[3]) / 2)
                search(hub, x, y, r, n, f"P1b 稳压器：输入 {sorted(in_nets)} 朝外、输出 {sorted(out_nets)} 朝 {main}")
                continue
            nets = {v for v in pins.get(hub, {}).values() if not is_ground(v)}
            best = max((o for o in place), key=lambda o: sum(v in nets for v in pins.get(o, {}).values()), default=main)
            shared = [v for v in pins.get(best, {}).values() if v in nets]
            ob = place[best]
            opad = next((q for q in rotated_pads(fps[best], ob["rotation"], direction) if q["net"] in shared), None)
            ax, ay = (ob["x"] + opad["dx"], ob["y"] + opad["dy"]) if opad else (mcx, mcy)
            n = (ax - mcx, ay - mcy)
            n = max([(1, 0), (-1, 0), (0, 1), (0, -1)], key=lambda v: v[0] * n[0] + v[1] * n[1]) if any(n) else (-1, 0)
            b = occupied(hub, 0, rotated_pads(fps[hub], 0, direction))
            edge = {(1, 0): mb[2] - ax - b[0], (-1, 0): mb[0] - ax - b[2], (0, 1): mb[3] - ay - b[1], (0, -1): mb[1] - ay - b[3]}[n]
            gap = 3 * MIL
            x = ax + (edge + n[0] * gap if n[0] else 0)
            y = ay + (edge + n[1] * gap if n[1] else 0)
            search(hub, x, y, pair_orientation.get(hub,0), n, f"P1b 次级芯片，靠近 {best}（共享 {sorted(set(shared))}）")
        place_caps()

    def place_caps() -> None:
        """P3b：非主芯片的滤波电容放在其服务器件（稳压器、连接器）的对应引脚旁。服务器件尚未放置的跳过，之后再放。"""
        for cap, owner in hub_caps.items():
            if owner not in place or cap in place:
                continue
            pnet = next(v for v in pins[cap].values() if is_power(v))
            o = place[owner]
            # 同一网络有多个焊盘时（如稳压器 VOUT 引脚与散热片）：输出电容（该网络也给主芯片供电）取离主芯片最近的焊盘，
            # 输入电容取最远的焊盘，使电容落在各自的电源域一侧
            cands = [q for q in rotated_pads(fps[owner], o["rotation"], direction) if q["net"] == pnet]
            if "near" in hints.get(cap,{}):
                target = hints[cap]["near"]
                cands = [p for p in cands if f"{owner}.{p['num']}" == target]
                if not cands:
                    raise SpecError([f"{cap}.near={target} 在服务器件 {owner} 上缺少对应电源焊盘"])
            feeds_main = owner != main and any(v == pnet for v in pins.get(main, {}).values())
            dist = lambda q: math.hypot(o["x"] + q["dx"] - mcx, o["y"] + q["dy"] - mcy)
            opad = (min if feeds_main else max)(cands, key=dist)
            ax, ay = o["x"] + opad["dx"], o["y"] + opad["dy"]
            ob = board.rects[owner]
            d = {(-1, 0): ax - ob[0], (1, 0): ob[2] - ax, (0, -1): ay - ob[1], (0, 1): ob[3] - ay}
            pwr = next(k for k, v in pins[cap].items() if is_power(v))
            gnd = next(k for k, v in pins[cap].items() if is_ground(v))
            rule = f"P3b 滤波电容，靠近 {owner}.{opad['num']}（{pnet}）"
            # 先试焊盘所在的边；被挡住时试两个侧边（输出电容取靠主芯片的一侧优先，输入电容相反），都能对齐直连
            nearest = min(d, key=d.get)
            side = sorted((v for v in d if v != nearest and v != (-nearest[0], -nearest[1])),
                          key=lambda v: (1 if feeds_main else -1) * math.hypot(ax + v[0] * 50 - mcx, ay + v[1] * 50 - mcy))
            order = [nearest] + side
            if "edge" in o:  # 连接器的滤波电容：不放在朝板边的一侧，先试朝板内的一侧
                e = EDGE_NORMAL[o["edge"]]
                order = [(-e[0], -e[1])] + [v for v in order if v not in (e, (-e[0], -e[1]))]
            cand = []
            for n in order:
                r = _rot_aligning(fps[cap], pwr, gnd, n, direction)
                ps = {q["num"]: q for q in rotated_pads(fps[cap], r, direction)}
                reach = d[n] + CAP_GAP
                cand.append((ax + n[0] * reach - ps[pwr]["dx"], ay + n[1] * reach - ps[pwr]["dy"], r, n))
            if not any(try_align(cap, x, y, r, n, rule + f"，{EDGE_NAME[n]}侧") for x, y, r, n in cand):
                x, y, r, n = cand[0]
                search(cap, x, y, r, n, rule)

    def compact() -> None:
        """P9 紧凑（自动板框）。前面的规则逐个器件贪心放置，会把稳压器链、连接器推得离主芯片很远（ch340-3v3-mini 实测
        26.5 × 26.5 mm，手工摆到 22.5 × 16.6 mm），电源也不是从入口顺下来的。这里把器件按依附关系成组
        （锚点取自排布规则里引用的「位号.引脚」：滤波电容随稳压器、挂在连接器上的电阻随连接器），整组刚性移动，组内对齐直连不变：
          · 主芯片与直接挂在主芯片上的器件（去耦电容等）不动，P3 距离不变；规格指定坐标的不动；
          · 连接器只沿板边法向朝板内平移（不沿板边滑动，保住与主芯片的直线对齐），并且仍是该板边方向最外侧的器件；
          · 组根必须是不挂在别的器件上的器件（稳压器、连接器等）；根挂在主芯片上的链整条不动；
          · 其余组（如稳压器 + 滤波电容）还可整组旋转 90° 的倍数——电源从入口开始：连线长度里电源网络按两倍计，
            稳压器会转到输入朝电源入口、输出朝负载；
          · 每一步都满足器件间距（P6）与电源出线走廊（P8，走廊随连接器移动）；
          · 不拉长连线：该组到组外同网络最近焊盘的距离之和（电源 × 2，地走铺铜不计）不比移动前长；
          · 选法：代价 = 占用面积 + COMPACT_WIRE × 连线长度（1 mm 连线约折 1 mm² 面积），取代价最小、且面积不变大的方案；
            只接受让代价下降的移动，所以一定收敛。离主芯片远的组先动。"""
        import re as _re
        pinned = {r for r, pl in place.items() if str(pl.get("rule", "")).startswith(("P0", "P1 提示坐标"))}   # 规格指定坐标的不动
        anchor = {}
        refs_by_len = sorted(place, key=len, reverse=True)

        def first_ref(text: str, me: str) -> str | None:
            """规则说明里最早出现的「位号.引脚」的位号：按已知位号精确匹配（任何合法位号写法都认，如 U1_A、J-USB1；
            前面不能紧挨字母数字，避免 U1 被当成 U10 的一部分；同一位置取最长的位号）。"""
            best = None
            for cand in refs_by_len:
                if cand == me:
                    continue
                for m in _re.finditer(_re.escape(cand) + r"\.", text):
                    i = m.start()
                    if i > 0 and (text[i - 1].isalnum() or text[i - 1] in "_-"):
                        continue
                    if best is None or i < best[0]:
                        best = (i, cand)
                    break
            return best[1] if best else None
        for ref, pl in place.items():
            anchor[ref] = first_ref(pl["rule"], ref)

        def root(ref: str) -> str:
            seen = set()
            while anchor.get(ref) and anchor[ref] != main and ref not in seen:
                seen.add(ref)
                ref = anchor[ref]
            return ref
        groups: dict[str, list[str]] = {}
        for ref in place:
            if ref == main or anchor.get(ref) == main or ref in pinned:
                continue
            r = root(ref)
            if r != main and r not in pinned and anchor.get(r) is None:   # 根挂在主芯片上的链（如 R→LED）整条不动，保住对齐直连
                groups.setdefault(r, []).append(ref)
        if not groups:
            return
        conn_edge = {r: place[r]["edge"] for r in place if "edge" in place[r]}
        state = {m: (place[m]["x"], place[m]["y"], place[m]["rotation"]) for m in place}
        cache: dict = {}

        def rp(m: str, r: int) -> list[dict]:
            if (m, r) not in cache:
                cache[(m, r)] = rotated_pads(fps[m], r, direction)
            return cache[(m, r)]
        # 编辑器旋转方向（ccw / cw）下，器件旋转 90° 时焊盘偏移怎么转：用一个偏心焊盘实测，组内位置按同一方向转
        sense = 1
        for m in place:
            q0 = next((q for q in rp(m, 0) if abs(q["dx"]) + abs(q["dy"]) > 1), None)
            if q0:
                q1 = next(q for q in rp(m, 90) if q["num"] == q0["num"])
                sense = 1 if abs(q1["dx"] + q0["dy"]) < 1 and abs(q1["dy"] - q0["dx"]) < 1 else -1
                break

        def rot(vx: float, vy: float, k: int) -> tuple[float, float]:
            for _ in range(k % 4):
                vx, vy = (-vy, vx) if sense > 0 else (vy, -vx)
            return vx, vy

        def rect_of(m: str, x: float, y: float, r: int):
            b = occupied(m, r, rp(m, r))
            return (x + b[0], y + b[1], x + b[2], y + b[3])

        net_pads: dict[str, list] = {}

        def pads_at(m: str, x: float, y: float, r: int):
            return [(pins.get(m, {}).get(q["num"]) or "", x + q["dx"], y + q["dy"]) for q in rp(m, r)]

        from .power import power_tree
        sources = {n: set(r.get("source") or []) for n, r in power_tree(spec)["rails"].items()}   # 电源网络 → 入口器件

        def wire(members: list[str], trial: dict, others: dict | None = None) -> float:
            """组到组外同网络焊盘的距离之和；电源网络按两倍计，并且只量到这路电源的入口（电源从入口开始，不把
            对外输出这路电源的排针脚当来源）。"""
            mem = set(members)
            if others is None:
                others = outside(members)
            total = 0.0
            for m in members:
                for net, px, py in pads_at(m, *trial[m]):
                    if net and not is_ground(net) and others.get(net):
                        d = min(math.hypot(px - a, py - b) for a, b in others[net])
                        total += d * (2 if is_power(net) else 1)
            return total

        def outside(members: list[str]) -> dict:
            """组外各网络的焊盘位置；电源网络只取这路电源的入口器件（电源从入口开始）。"""
            mem = set(members)
            others: dict[str, list] = {}
            for o, (x, y, r) in state.items():
                if o in mem:
                    continue
                for net, px, py in pads_at(o, x, y, r):
                    if not net or is_ground(net):
                        continue
                    if sources.get(net) and o not in sources[net] and not (sources[net] & mem):
                        continue
                    others.setdefault(net, []).append((px, py))
            return others

        def span() -> tuple[float, float, float, float]:
            rs = board.rects.values()
            return (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))

        def area(b) -> float:
            return (b[2] - b[0]) * (b[3] - b[1])

        def edges_ok() -> bool:
            b = span()
            for c, e in conn_edge.items():
                r = board.rects[c]
                if (e == "left" and r[0] > b[0] + 0.5) or (e == "right" and r[2] < b[2] - 0.5) or \
                        (e == "bottom" and r[1] > b[1] + 0.5) or (e == "top" and r[3] < b[3] - 0.5):
                    return False
            return True

        def hit(a, b) -> bool:
            return a[0] < b[2] + CLEAR and b[0] < a[2] + CLEAR and a[1] < b[3] + CLEAR and b[1] < a[3] + CLEAR

        def apply(members: list[str], trial: dict, commit: bool):
            """把整组放到 trial（位号 → (x, y, 旋转)）；满足间距、走廊、连接器仍在板边最外侧时返回移动后的占用范围，否则 None。"""
            old = {m: board.rects.pop(m) for m in members}
            keeps = {k: board.keep.pop(k) for k in [k for k in board.keep if k.split(".")[0] in members]}
            new = {m: rect_of(m, *trial[m]) for m in members}
            nk = {}
            for k, (r, net) in keeps.items():
                c = k.split(".")[0]
                dx, dy = trial[c][0] - state[c][0], trial[c][1] - state[c][1]
                nk[k] = ((r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy), net)
            ok = all(board.fits(m, r) for m, r in new.items()) and \
                all(not hit(r, o) for _, (r, net) in nk.items() for k2, o in board.rects.items() if net not in board.nets.get(k2, set()))
            board.rects.update(new)
            board.keep.update(nk)
            res = span() if ok and edges_ok() else None
            if res is not None and commit:
                for m in members:
                    state[m] = trial[m]
                return res
            board.rects.update(old)
            for k in nk:
                board.keep.pop(k)
            board.keep.update(keeps)
            return res

        grid = [i * COMPACT_STEP for i in range(-int(COMPACT_RANGE / COMPACT_STEP), int(COMPACT_RANGE / COMPACT_STEP) + 1)]

        def run(order: list[str]) -> set[str]:
            changed: set[str] = set()
            for _ in range(12):
                progress = False
                for g in order:
                    members = groups[g]
                    here = {m: state[m] for m in members}
                    outs = outside(members)
                    a0, w0 = area(span()), wire(members, here, outs)
                    cx, cy = state[g][0], state[g][1]
                    turns = [0] if g in conn_edge else [0, 1, 2, 3]
                    found = []

                    def offsets(k: int):
                        """先在 2 倍步长的粗网格上试，再在粗网格最好的几个点附近按步长细调（与全网格结果相近，快约 4 倍）。"""
                        coarse = [(dx, dy) for dx in grid[::2] for dy in grid[::2]]
                        yield from coarse
                        top = sorted((f for f in found if f[3] == k), key=lambda f: f[0] + COMPACT_WIRE * f[1])[:4]
                        for f in top:
                            for ex in (-COMPACT_STEP, 0.0, COMPACT_STEP):
                                for ey in (-COMPACT_STEP, 0.0, COMPACT_STEP):
                                    if ex or ey:
                                        yield (f[4] + ex, f[5] + ey)
                    for k in turns:
                        base = {}
                        for m in members:
                            vx, vy = rot(state[m][0] - cx, state[m][1] - cy, k)
                            base[m] = (cx + vx, cy + vy, (state[m][2] + 90 * k) % 360)
                        for dx, dy in offsets(k):
                                if not k and not dx and not dy:
                                    continue
                                if g in conn_edge:          # 连接器只沿法向朝板内移动（沿板边平移会破坏与主芯片的直线对齐）
                                    nx, ny = EDGE_NORMAL[conn_edge[g]]
                                    if dx * nx + dy * ny > 0 or dx * ny or dy * nx:
                                        continue
                                trial = {m: (x + dx, y + dy, r) for m, (x, y, r) in base.items()}
                                sp = apply(members, trial, commit=False)
                                if sp is None:
                                    continue
                                w = wire(members, trial, outs)
                                if w > w0 + 0.5:
                                    continue                   # 不拉长连线
                                a = area(sp)
                                found.append((a, w, trial, k, dx, dy))
                    found = [f for f in found if f[0] <= a0 + 1e-6]           # 板子不变大
                    if not found:
                        continue
                    a, w, trial = min(found, key=lambda f: f[0] + COMPACT_WIRE * f[1])[:3]
                    if a + COMPACT_WIRE * w < a0 + COMPACT_WIRE * w0 - 1:
                        apply(members, trial, commit=True)
                        changed.update(members)
                        progress = True
                if not progress:
                    break
            return changed

        # 几种组的先后顺序各跑一遍（组少时全排列），取「面积 + 连线」总代价最小的结果：贪心顺序会落在不同的局部最优
        import itertools
        names = sorted(groups, key=lambda g: -math.hypot(state[g][0] - mcx, state[g][1] - mcy))
        orders = [list(o) for o in itertools.permutations(names)] if len(names) <= 4 else \
            [names, names[::-1], sorted(names, key=lambda g: -len(groups[g])), sorted(names)]
        snap = (dict(board.rects), dict(board.keep), dict(state))
        best = None
        for order in orders:
            board.rects.clear(); board.rects.update(snap[0])
            board.keep.clear(); board.keep.update(snap[1])
            state.clear(); state.update(snap[2])
            ch = run(order)
            cost = area(span()) + COMPACT_WIRE * sum(wire(groups[g], {m: state[m] for m in groups[g]}) for g in groups)
            if best is None or cost < best[0] - 1:
                best = (cost, dict(board.rects), dict(board.keep), dict(state), ch)
        _, rects, keep, st_, changed = best
        board.rects.clear(); board.rects.update(rects)
        board.keep.clear(); board.keep.update(keep)
        state.clear(); state.update(st_)
        for m in changed:
            x, y, r = state[m]
            pl = place[m]
            note = f"；P9 紧凑：随 {root(m)} 组" + (f"旋转 {(r - pl['rotation']) % 360}°、" if r != pl["rotation"] else "") + \
                f"平移 ({(x - pl['x']) / MIL:+.1f}, {(y - pl['y']) / MIL:+.1f}) mm"
            pl["x"], pl["y"], pl["rotation"] = round(x, 1), round(y, 1), r
            pl["rule"] += note

    place_clocks()
    if auto:  # 先放主芯片周围的器件，再放稳压器等次级芯片，再按器件群放连接器，最后放挂在连接器上的器件
        place_others()
        place_hubs()
        place_clocks()
        place_connectors()
        place_caps()
        place_others()
        pending = place_others(final=True)
    else:
        place_hubs()
        place_clocks()
        place_connectors()
        place_caps()
        place_others()
        pending = place_others(final=True)
    for ref in pending:
        search(ref, mcx, mb[1] - 2 * MIL, 0, (0, -1), "P6 其余器件")

    if auto and compact_pass:
        compact()

    board_mil = (board.w, board.h)
    if auto:  # 板框 = 器件占用范围 + 四周留边，尺寸向上取整到 0.5 mm，再整体平移到原点
        margin = spec.board_margin * MIL
        x0 = min(r[0] for r in board.rects.values())
        y0 = min(r[1] for r in board.rects.values())
        x1 = max(r[2] for r in board.rects.values())
        y1 = max(r[3] for r in board.rects.values())
        step = 0.5 * MIL
        w = math.ceil((x1 - x0 + 2 * margin) / step) * step
        h = math.ceil((y1 - y0 + 2 * margin) / step) * step
        dx = (w - (x1 - x0)) / 2 - x0
        dy = (h - (y1 - y0)) / 2 - y0
        for pl in place.values():
            pl["x"] = round(pl["x"] + dx, 1)
            pl["y"] = round(pl["y"] + dy, 1)
        board_mil = (round(w, 1), round(h, 1))
        notes.append(f"自动板框 {w / MIL:.1f}×{h / MIL:.1f} mm（器件占用 {(x1 - x0) / MIL:.1f}×{(y1 - y0) / MIL:.1f} mm，四周留边 {spec.board_margin} mm）")

    return {"placements": list(place.values()), "decapPairs": decap_pairs, "main": main, "notes": notes,
            "filterOwners": hub_caps,
            **({"bodies": bodies} if bodies else {}),
            "rotationDirection": direction, "boardMil": list(board_mil), "autoBoard": auto,
            "entryKeep": sorted(board.keep)}


EDGES = ("left", "right", "top", "bottom")
EDGE_SCAN_MAX = 3            # P2b：用户没指定板边的连接器最多 3 个时自动比较板边组合（4 × 3 × 2 = 24 种）
EDGE_SCAN_KEEP = 3           # 快速初筛后取最好的几种做完整排布（含紧凑）


def plan_pcb(spec: DesignSpec, fps: dict[str, dict], board_mil: tuple[float, float], direction: str) -> dict:
    """排布入口。P2b 自动选板边（自动板框时）：连接器靠哪条板边对板子大小与连线影响最大（ch340-3v3-mini 实测默认 26.5 × 26.5 mm；
    AHT20 小板默认 12.5 × 34 mm 还布线失败，换一组板边是 19 × 18 mm）。用户没写 `edge` 的连接器（不超过 EDGE_SCAN_MAX 个）
    把各种板边组合（不同连接器尽量不同边）都快速排一遍：排布规则要全过，按「面积 + 飞线长度」初筛，取最好的几种（含默认方案）
    做完整排布（含 P9 紧凑），选「面积 + 飞线」最小的。用户写了 edge 的照用户的；规格指定坐标的连接器不参与。"""
    import dataclasses
    import itertools
    base = _plan_pcb_once(spec, fps, board_mil, direction)
    if not spec.board_auto:
        return base
    hints = spec.pcb_placement
    conns = [p["ref"] for p in base["placements"] if "edge" in p and "edge" not in hints.get(p["ref"], {})
             and "atMm" not in hints.get(p["ref"], {})]
    if not conns or len(conns) > EDGE_SCAN_MAX:
        return base

    def cost(plan: dict) -> tuple[bool, float]:
        pads = pads_from_plan(fps, plan)
        chk = check_pcb(pads, tuple(plan["boardMil"]), spec, plan)
        w, h = plan["boardMil"]
        return chk["ok"], (w / MIL) * (h / MIL) + chk["ratsnestMm"]

    def with_edges(combo) -> DesignSpec:
        new = {k: dict(v) for k, v in hints.items()}
        for ref, e in zip(conns, combo):
            new.setdefault(ref, {})["edge"] = e
        return dataclasses.replace(spec, pcb_placement=new)
    default = tuple(next(p["edge"] for p in base["placements"] if p["ref"] == r) for r in conns)
    combos = [c for c in itertools.product(EDGES, repeat=len(conns)) if len(set(c)) == len(c) or len(conns) > len(EDGES)]
    quick = []
    for c in combos:
        ok, v = cost(_plan_pcb_once(with_edges(c), fps, board_mil, direction, compact_pass=False))
        if ok:
            quick.append((v, c))
    quick.sort()
    finalists = [c for _, c in quick[:EDGE_SCAN_KEEP]]
    if default not in finalists:
        finalists.append(default)
    best = None
    for c in finalists:
        plan = base if c == default else _plan_pcb_once(with_edges(c), fps, board_mil, direction)
        ok, v = cost(plan)
        if ok and (best is None or v < best[0] - 1e-6):
            best = (v, c, plan)
    if best is None or best[1] == default:
        if best is not None:
            base["notes"].append(f"P2b 自动选板边：比较 {len(combos)} 种组合，默认方案最好（" +
                                 "、".join(f"{r}={e}" for r, e in zip(conns, default)) + "）")
        return base
    v, c, plan = best
    plan["notes"].append(f"P2b 自动选板边：比较 {len(combos)} 种组合，选 " + "、".join(f"{r}={e}" for r, e in zip(conns, c))
                         + f"（面积 + 飞线 {v:.0f}，默认方案 {cost(base)[1]:.0f}）")
    for pl in plan["placements"]:
        if pl["ref"] in conns:
            pl["rule"] = pl["rule"].replace("P2 ", "P2b 自动选板边：", 1)
    return plan


def pads_from_plan(fps: dict[str, dict], plan: dict) -> dict:
    """不连接编辑器，按排布结果算出各焊盘绝对坐标（与 pcb_apply 读回的格式相同），用于离线复现与测试。"""
    out = {}
    for pl in plan["placements"]:
        fp = fps[pl["ref"]]
        ps = []
        for p in fp["pads"]:
            dx, dy = rot_vec(p["dx"], p["dy"], pl["rotation"], plan["rotationDirection"])
            ps.append({"num": p["num"], "x": round(pl["x"] + dx, 2), "y": round(pl["y"] + dy, 2),
                       "rot": ((p["rot"] or 0) + pl["rotation"]) % 360, "w": p["w"], "h": p["h"], "net": p["net"], "tht": p.get("tht", False), **{k:p[k] for k in ("layer","shape") if k in p}})
        out[pl["ref"]] = {"x": pl["x"], "y": pl["y"], "rotation": pl["rotation"], "pads": ps}
        footprint = fp.get("footprint")
        if footprint:
            out[pl["ref"]]["footprintName"] = footprint["name"] if isinstance(footprint, dict) else footprint
    return out


# ---------------------------------------------------------------- 核对与指标 ----

def _mst(points: list[tuple[float, float]]) -> tuple[float, list]:
    if len(points) < 2:
        return 0.0, []
    seen, edges, total = {0}, [], 0.0
    best = {i: (math.dist(points[0], points[i]), 0) for i in range(1, len(points))}
    while best:
        i = min(best, key=lambda k: best[k][0])
        d, j = best.pop(i)
        seen.add(i)
        total += d
        edges.append((points[j], points[i]))
        for k in best:
            dk = math.dist(points[i], points[k])
            if dk < best[k][0]:
                best[k] = (dk, i)
    return total, edges


def filter_summary(spans: list) -> str:
    """突出最远的一组，保留其余候选以便结合器件应用图判断。"""
    worst = spans[0]
    return f"P3b {len(spans)} 组，最远 {worst['cap']}→{worst['target']} 盘心 {worst['centerMm']} mm，核回路"


def check_pcb(pads: dict, board_mil: tuple[float, float], spec: DesignSpec, plan: dict | None = None) -> dict:
    """pads: 位号 → {x, y, rotation, pads: [{num, x, y, w, h, rot, net}]}（读回的绝对坐标，mil）。"""
    def is_power(net):
        return net_kind(net, spec.net_props) == "power"
    w, h = board_mil
    rect = {}
    for ref, c in pads.items():          # 焊盘实际外接框（按旋转取宽高）
        es = [_pad_extent(p) for p in c["pads"]]
        rect[ref] = (min(e[0] for e in es), min(e[1] for e in es), max(e[2] for e in es), max(e[3] for e in es))
    rules = []
    outside = [r for r, b in rect.items() if b[0] < 0 or b[1] < 0 or b[2] > w or b[3] > h]
    rules.append({"id": "P6a", "rule": "全部焊盘在板框内", "ok": not outside, "detail": outside})
    # P6b 器件间距：与排布时同一个标准（焊盘外接框外扩 COURTYARD 作器件外框，外框之间 ≥ PART_GAP），
    # 规格里用 atMm 指定坐标的器件同样要满足——否则贴着芯片管脚也能通过（2026-12-07 ch340-3v3-mini：C3 离 U1 焊盘 0.19 mm）
    refs = sorted(rect)
    need = CLEAR + 2 * COURTYARD
    close = []
    shapes = plan["bodies"] if plan and "bodies" in plan else {}
    for i, a in enumerate(refs):
        for b in refs[i + 1:]:
            if a in shapes and b in shapes and shapes[a]["layer"] != shapes[b]["layer"]:
                if not any(p["tht"] for ref in (a,b) for p in pads[ref]["pads"]):
                    continue
            g = _rect_gap(rect[a], rect[b])
            if g < need - 0.5:
                close.append(f"{a}–{b} 焊盘相距 {g / MIL:.2f} mm")
    assembly = {}
    if plan and "bodies" in plan:
        from .assembly import evaluate, messages
        assembly = evaluate(pads, plan["bodies"], plan["rotationDirection"])
        close.extend(messages({**assembly, "missing": [], "missingSilk": [], "overlaps": [o for o in assembly["overlaps"] if o["geometry"] == "多边形"]}))
    rules.append({"id": "P6b", "rule": (f"本体、丝印及焊盘安全框之间 ≥ {CLEAR / MIL:g} mm" if assembly else f"器件之间留空（外框外扩 {COURTYARD / MIL:.1f} mm、外框间 ≥ {CLEAR / MIL:g} mm，即焊盘相距 ≥ {need / MIL:.1f} mm）"),
                  "ok": not close, "detail": close})
    by = {r: {p["num"]: p for p in c["pads"]} for r, c in pads.items()}
    pins = spec.pins_by_ref()
    filter_spans = []
    if plan:
        # P8 电源出线走廊：排布时不让别的网络的器件挡在连接器电源脚前面；检查按读回的实际焊盘位置重算走廊再核对，
        # 规格里用 atMm 指定坐标的器件同样要满足
        from .netclass import net_props
        widths = net_props(spec)
        court = {r: (b[0] - COURTYARD, b[1] - COURTYARD, b[2] + COURTYARD, b[3] + COURTYARD) for r, b in rect.items()}
        blocked = []
        for pl in plan["placements"]:
            ref, edge = pl["ref"], pl.get("edge")
            if not edge or ref not in pads:
                continue
            ix, iy = (-EDGE_NORMAL[edge][0], -EDGE_NORMAL[edge][1])
            for q in pads[ref]["pads"]:
                net = pins.get(ref, {}).get(q["num"]) or q.get("net") or ""
                if not is_power(net):
                    continue
                e = _pad_extent(q)
                wd = max(ENTRY_WIDTH, float((widths.get(net) or {}).get("widthMil") or 0))
                if ix:
                    x0 = e[2] if ix > 0 else e[0]
                    zone = (min(x0, x0 + ix * ENTRY_LEN), q["y"] - wd / 2, max(x0, x0 + ix * ENTRY_LEN), q["y"] + wd / 2)
                else:
                    y0 = e[3] if iy > 0 else e[1]
                    zone = (q["x"] - wd / 2, min(y0, y0 + iy * ENTRY_LEN), q["x"] + wd / 2, max(y0, y0 + iy * ENTRY_LEN))
                for other, cb in court.items():
                    if other == ref or net in set(pins.get(other, {}).values()):
                        continue          # 同网络的器件（如正对 VBUS 的输入电容）可以在走廊里
                    if _rect_gap(cb, zone) <= 0 and not (cb[2] <= zone[0] or zone[2] <= cb[0] or cb[3] <= zone[1] or zone[3] <= cb[1]):
                        blocked.append(f"{other} 挡在 {ref}.{q['num']}（{net}）出线走廊")
        rules.append({"id": "P8", "rule": f"连接器电源脚前 {ENTRY_LEN / MIL:.1f} mm 出线走廊里没有别的网络的器件", "ok": not blocked, "detail": blocked})
        main = plan["main"]
        # P3b 同时复核规则放置和 atMm。多个同网焊盘按 near 或最近候选记录，盘心距仅供比较。
        for cap, owner in plan.get("filterOwners", {}).items():
            num, net = next((k, v) for k, v in pins[cap].items() if is_power(v))
            a = by[cap][num]
            near = spec.pcb_placement.get(cap, {}).get("near")
            target_pin = near.split(".", 1)[1] if near and near.startswith(owner + ".") else None
            candidates = [(math.hypot(a["x"]-b["x"], a["y"]-b["y"]), pin)
                          for pin,b in by[owner].items() if pins[owner].get(pin) == net
                          and target_pin in (None, pin)]
            if not candidates:
                raise SpecError([f"P3b {cap}.{num} 缺少 {owner} 的 {net} 目标焊盘，核对 near 和封装"])
            distance, pin = min(candidates)
            filter_spans.append(dict(cap=f"{cap}.{num}", target=f"{owner}.{pin}", net=net,
                                     centerMm=round(distance / MIL, 3)))
        filter_spans.sort(key=lambda s: s["centerMm"], reverse=True)
        for cap, pr in plan.get("decapPairs", {}).items():
            pwr = next(k for k, v in pins[cap].items() if is_power(v))
            d = math.dist((by[cap][pwr]["x"], by[cap][pwr]["y"]), (by[main][pr["vdd"]]["x"], by[main][pr["vdd"]]["y"])) / MIL
            rules.append({"id": "P3", "rule": f"{cap} 电源焊盘到 {main}.{pr['vdd']} ≤ 3 mm", "ok": d <= 3, "detail": round(d, 2)})
        for pl in plan["placements"]:
            if "edge" in pl:
                left, bottom, right, top = rect[pl["ref"]]
                distances = {"left": left, "right": w - right, "bottom": bottom, "top": h - top}
                d = distances[pl["edge"]] / MIL
                rules.append({"id": "P2", "rule": f"{pl['ref']} 靠{pl['edge']}板边 ≤ 3 mm", "ok": d <= 3, "detail": round(d, 2)})
    nets: dict[str, list] = {}
    for r, c in pads.items():
        for p in c["pads"]:
            if p["net"]:
                nets.setdefault(p["net"], []).append((p["x"], p["y"]))
    rats = {n: _mst(pts) for n, pts in nets.items()}
    return {**({"assembly": assembly} if assembly else {}), "ok": all(r["ok"] for r in rules), "rules": rules,
            "filterSpans": filter_spans, "ratsnestMm": round(sum(v[0] for v in rats.values()) / MIL, 1),
            "ratsnestByNet": {n: round(v[0] / MIL, 1) for n, v in rats.items()}, "rects": rect,
            "ratsEdges": {n: v[1] for n, v in rats.items()}}
