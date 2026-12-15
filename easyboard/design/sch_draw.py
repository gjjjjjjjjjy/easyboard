"""原理图绘制规划：按网络性质决定画法，便于人工审核。纯函数，不依赖 EDA。

绘制规则（每次运行在报告中统计）：
  S1 电源 / 地用电源符号：芯片引脚引出短线后接朝外的符号；竖放无源器件电源朝上、地朝下。
  S2 只在一个功能块内、两端点的信号网络画真实导线；串联器件沿所连芯片引脚所在的行向外排开，导线为直线。
  S3 跨功能块的信号（或多端点网络）用引出线 + 网络标签，标签只出现在块的接口处。
  S4 去耦电容在芯片下方排成一行，竖放；独立外围器件按实际外框排成行列。
  S5 器件、导线、符号、标签互不重叠；统计导线交叉、导线穿过器件，写入可读性指标。
坐标单位约 10 mil，Y 轴向上，引脚连接点全部落在 10 单位网格上。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .sch_layout import (ZONE_PAD, ZONE_TITLE, _natural, infer_blocks, is_ground, is_power, label_len, GAP, REGIONS, functional_sheets, zone_size,
                         rotate_geom)
from .spec import DesignSpec

G = 10
POWER_STUB, GROUND_STUB, LABEL_STUB, CHAIN_WIRE = 20, 40, 40, 30
OUT = {"left": (-1, 0), "right": (1, 0), "top": (0, 1), "bottom": (0, -1)}
# 符号朝向 → 旋转角（实测：电源 0° 朝上、90° 朝左；地 0° 朝下、90° 朝右，均为逆时针）
FLAG_ROT = {"Power": {"up": 0, "left": 90, "down": 180, "right": 270},
            "Ground": {"down": 0, "right": 90, "up": 180, "left": 270}}


def flag_rect(kind: str, x: float, y: float, d: str, net: str) -> tuple:
    t = max(10, 5 * len(net))  # 文字长度
    if kind == "Power":
        # 实测：横放时竖条高 10、网络名竖排紧贴其外，竖向占位约为文字长度的一半
        return {"up": (x - t / 2, y, x + t / 2, y + 20), "down": (x - t / 2, y - 20, x + t / 2, y),
                "left": (x - 20, y - t / 2, x, y + t / 2), "right": (x, y - t / 2, x + 20, y + t / 2)}[d]
    return {"down": (x - 10, y - 20, x + 10, y), "up": (x - 10, y, x + 10, y + 20),
            "left": (x - 20, y - 10, x, y + 10), "right": (x, y - 10, x + 20, y + 10)}[d]


def overlap(a: tuple, b: tuple, m: float = 1) -> bool:
    return a[0] < b[2] + m and b[0] < a[2] + m and a[1] < b[3] + m and b[1] < a[3] + m


@dataclass
class Draw:
    name: str
    parts: dict = field(default_factory=dict)     # ref -> {x, y, rotation}
    wires: list = field(default_factory=list)     # {line: [[x,y],...], net?: 显示标签时才有}
    flags: list = field(default_factory=list)     # {type, net, x, y, rotation}
    rects: list = field(default_factory=list)     # (x0, y0, x1, y1, owner)

    def free(self, r: tuple, ignore: tuple = ()) -> bool:
        return all(not overlap(r, o[:4]) for o in self.rects if o[4] not in ignore)

    def bounds(self) -> tuple:
        return (min(o[0] for o in self.rects), min(o[1] for o in self.rects),
                max(o[2] for o in self.rects), max(o[3] for o in self.rects))


class Planner:
    def __init__(self, spec: DesignSpec, geom: dict[str, dict], block_refs: list[str], name: str):
        self.spec, self.geom, self.refs = spec, geom, block_refs
        self.pins = spec.pins_by_ref()
        self.d = Draw(name)
        self.ends: dict[str, list[str]] = {}
        for n, es in spec.nets.items():
            self.ends[n] = es
        self.done_pins: set[str] = set()
        self.differential_nets = spec.differential_nets

    # ---- 网络分类
    def local2(self, net: str) -> bool:
        es = self.ends.get(net, [])
        return len(es) == 2 and all(e.split(".")[0] in self.refs for e in es) \
            and net not in self.differential_nets and not (is_power(net) or is_ground(net))

    def other_end(self, net: str, me: str) -> str | None:
        return next((e for e in self.ends.get(net, []) if e != me), None)

    # ---- 器件几何
    def part_rect(self, ref: str, x: float, y: float, rot: int) -> tuple:
        g = rotate_geom(self.geom[ref], rot)
        b = g["fullBBox"]
        sides = {p["side"] for p in g["pins"]}
        text_right = 45 if sides <= {"top", "bottom"} else 0
        text_tb = 0 if sides <= {"top", "bottom"} else 13
        return (x + b["minX"], y + b["minY"] - text_tb, x + b["maxX"] + text_right, y + b["maxY"] + text_tb)

    def pin_pt(self, ref: str, num: str, x: float, y: float, rot: int) -> tuple[float, float, str]:
        p = next(q for q in rotate_geom(self.geom[ref], rot)["pins"] if str(q["pinNumber"]) == str(num))
        return x + p["x"], y + p["y"], p["side"]

    def commit_part(self, ref: str, x: float, y: float, rot: int) -> None:
        self.d.parts[ref] = {"x": x, "y": y, "rotation": rot}
        self.d.rects.append((*self.part_rect(ref, x, y, rot), ref))

    # ---- 引脚终端：电源符号或标签
    def terminal(self, ref: str, num: str, x: float, y: float, side: str, stub: float | None = None, commit: bool = True):
        """引脚终端：电源 / 地符号或网络标签。commit=True 时先检查与已放元素是否重叠，重叠就加长引线（+30/60/90）。
        返回 (rects, wires, flags)。"""
        net = self.pins[ref].get(str(num))
        dx, dy = OUT[side]
        power_or_ground = is_power(net) or is_ground(net)
        kind = ("Power" if is_power(net) else "Ground") if power_or_ground else None
        base = stub if stub is not None else ((POWER_STUB if kind == "Power" else GROUND_STUB) if kind else LABEL_STUB)
        owner = f"{ref}.{num}"

        def build(L: float):
            ex, ey = x + dx * L, y + dy * L
            rr, ww, ff = [], [], []
            if kind:
                d = {(-1, 0): "left", (1, 0): "right", (0, 1): "up", (0, -1): "down"}[(dx, dy)]
                ww.append({"line": [[x, y], [ex, ey]]})
                ff.append({"type": kind, "net": net, "x": ex, "y": ey, "rotation": FLAG_ROT[kind][d]})
                rr.append((min(x, ex), min(y, ey) - 1, max(x, ex), max(y, ey) + 1, owner))
                rr.append((*flag_rect(kind, ex, ey, d, net), owner))
            else:
                ww.append({"line": [[x, y], [ex, ey]], "net": net})
                if dx:  # 标签文字在导线上方、居中于引线中点
                    mid, half = (x + ex) / 2, 2.5 * len(net) + 2
                    rr.append((min(x, ex), y - 1, max(x, ex), y + 1, owner))
                    rr.append((mid - half, y + 1, mid + half, y + 9, owner))
                else:
                    rr.append((x - 1, min(y, ey), x + 9, max(y, ey), owner))
            return rr, ww, ff

        rects, wires, flags = build(base)
        if commit and stub is None:
            for L in (base, base + 30, base + 60, base + 90):
                cand = build(L)
                if all(self.d.free(r[:4], (ref, owner)) for r in cand[0]):
                    rects, wires, flags = cand
                    break
        if commit:
            self.d.rects += rects
            self.d.wires += wires
            self.d.flags += flags
            self.done_pins.add(owner)
        return rects, wires, flags

    # ---- 相邻同网络的电源 / 地引脚：连成一组，只放一个符号（S1b）
    def runs(self, ref: str, pts: list[tuple]) -> list[list[tuple]]:
        """pts: [(脚号, x, y, side)]。同一侧、位置相邻（间距 ≤ 2 格）且同为某个电源 / 地网络的引脚，≥ 2 个成一组。"""
        out = []
        for side in ("left", "right", "top", "bottom"):
            along = 1 if side in ("left", "right") else 0
            row = sorted((t for t in pts if t[3] == side), key=lambda t: t[1 + along])
            cur: list[tuple] = []
            for t in row:
                net = self.pins.get(ref, {}).get(t[0])
                ok = net and (is_power(net) or is_ground(net))
                if cur and ok and net == self.pins[ref].get(cur[-1][0]) and abs(t[1 + along] - cur[-1][1 + along]) <= 2 * G:
                    cur.append(t)
                    continue
                if len(cur) >= 2:
                    out.append(cur)
                cur = [t] if ok else []
            if len(cur) >= 2:
                out.append(cur)
        return out

    def terminal_run(self, ref: str, run: list[tuple]) -> None:
        """一组相邻同网络引脚（S1b）：每个引脚各接一个符号，引线按阶梯逐个加长 30，使符号互不重叠。
        不用导线把它们连成一根：数据接口每次写入是独立的导线组，导线与导线相接不连通；画布接口虽能相接，
        但与数据接口混用时保存会互相覆盖（实测丢失整页导线），所以只用「引脚—导线—符号」这种可靠的连接方式。"""
        num0, _, _, side = run[0]
        net = self.pins[ref][num0]
        kind = "Power" if is_power(net) else "Ground"
        dx, dy = OUT[side]
        base = POWER_STUB if kind == "Power" else GROUND_STUB
        # 竖排（左 / 右侧）：地符号朝下，从最下面的引脚起由短到长；电源符号朝上，从最上面起。横排（上 / 下侧）：朝外，由一端起
        if side in ("left", "right"):
            order = sorted(run, key=lambda t: t[2] if kind == "Ground" else -t[2])
            d = "down" if kind == "Ground" else "up"
        else:
            order = sorted(run, key=lambda t: t[1])
            d = {(0, 1): "up", (0, -1): "down"}[(dx, dy)]
        for i, (num, x, y, _) in enumerate(order):
            L = base + 30 * i
            ex, ey = x + dx * L, y + dy * L
            self.d.wires.append({"line": [[x, y], [ex, ey]]})
            self.d.flags.append({"type": kind, "net": net, "x": ex, "y": ey, "rotation": FLAG_ROT[kind][d]})
            self.d.rects.append((min(x, ex), min(y, ey) - 1, max(x, ex), max(y, ey) + 1, ref))
            self.d.rects.append((*flag_rect(kind, ex, ey, d, net), ref))
            self.done_pins.add(f"{ref}.{num}")

    # ---- 串联链：沿行向外排开
    def chain_from(self, start_ref: str, start_pin: str) -> list[tuple[str, str, str]]:
        """从某引脚出发，沿两端点局部网络串起来的两脚器件：[(位号, 入脚, 出脚), ...]"""
        chain, net, here = [], self.pins[start_ref][start_pin], f"{start_ref}.{start_pin}"
        seen = {start_ref}
        while self.local2(net):
            nxt = self.other_end(net, here)
            ref, pin = nxt.split(".", 1)
            if ref in seen or ref in self.d.parts or len(self.geom[ref]["pins"]) != 2:
                break
            out = next(k for k in (str(p["pinNumber"]) for p in self.geom[ref]["pins"]) if k != pin)
            chain.append((ref, pin, out))
            seen.add(ref)
            net, here = self.pins[ref].get(out), f"{ref}.{out}"
            if net is None:
                break
        return chain

    def place_chain(self, x0: float, y0: float, d: int, chain: list, lead: bool = True, owner: str = "") -> bool:
        """链从 (x0, y0) 沿 x 方向 d 排开。entry_label=(位号, 脚)：链首需先画标签（无芯片的功能块）。"""
        for start in range(CHAIN_WIRE, 400, G):
            rects, wires, flags, parts = [], [], [], []
            cx = x0 + d * start
            prev = (x0, y0)
            ok = True
            for ref, pin_in, pin_out in chain:
                rot = None
                for r in (0, 180, 90, 270):
                    _, _, s_in = self.pin_pt(ref, pin_in, 0, 0, r)
                    if s_in == ("left" if d > 0 else "right"):
                        rot = r
                        break
                if rot is None:
                    ok = False
                    break
                px, py, _ = self.pin_pt(ref, pin_in, 0, 0, rot)
                ax, ay = cx - px, y0 - py
                rr = self.part_rect(ref, ax, ay, rot)
                parts.append((ref, ax, ay, rot))
                rects.append((*rr, ref))
                if lead or parts[:-1]:
                    wires.append({"line": [list(prev), [cx, y0]]})
                    rects.append((min(prev[0], cx), y0 - 1, max(prev[0], cx), y0 + 1, ref + ".w" if parts[:-1] else "lead"))
                ox, oy, s_out = self.pin_pt(ref, pin_out, ax, ay, rot)
                prev = (ox, oy)
                cx = ox + d * CHAIN_WIRE
            if not ok:
                return False
            last_ref, _, last_out = chain[-1]
            net = self.pins[last_ref].get(last_out)
            if net and not self.local2(net):
                side = "right" if d > 0 else "left"
                if is_power(net) or is_ground(net):  # 链尾接电源 / 地：短线后符号朝上 / 朝下
                    kind = "Power" if is_power(net) else "Ground"
                    ex = prev[0] + d * 20
                    wires.append({"line": [list(prev), [ex, prev[1]]]})
                    dirn = "up" if kind == "Power" else "down"
                    flags.append({"type": kind, "net": net, "x": ex, "y": prev[1], "rotation": FLAG_ROT[kind][dirn]})
                    rects += [(min(prev[0], ex), prev[1] - 1, max(prev[0], ex), prev[1] + 1, "t"),
                              (*flag_rect(kind, ex, prev[1], dirn, net), "t")]
                else:
                    r_, w_, f_ = self.terminal(last_ref, last_out, prev[0], prev[1], side, commit=False)
                    rects += r_
                    wires += w_
                    flags += f_
            if all(self.d.free(r[:4], (owner,) if r[4] == "lead" else ()) for r in rects):
                for ref, ax, ay, rot in parts:
                    self.d.parts[ref] = {"x": ax, "y": ay, "rotation": rot}
                self.d.rects += rects
                self.d.wires += wires
                self.d.flags += flags
                for ref, a, b in chain:
                    self.done_pins |= {f"{ref}.{a}", f"{ref}.{b}"}
                return True
        return False

    # ---- 功能块
    def plan(self) -> Draw:
        refs = self.refs
        main = max(refs, key=lambda r: len(self.geom[r]["pins"]))
        main = main if len(self.geom[main]["pins"]) >= 3 else None
        decaps = sorted((r for r in refs if r != main and len(self.geom[r]["pins"]) == 2
                         and len({q["side"] for q in self.geom[r]["pins"]}) == 2
                         and any(is_ground(n) for n in self.pins.get(r, {}).values())
                         and any(is_power(n) for n in self.pins.get(r, {}).values())), key=_natural)
        if main:
            g = rotate_geom(self.geom[main], 0)
            p0 = g["pins"][0]
            mx, my = -p0["x"] % G, -p0["y"] % G  # 让引脚落在网格上
            self.commit_part(main, mx, my, 0)
            pts = sorted(((str(p["pinNumber"]), mx + p["x"], my + p["y"], p["side"]) for p in g["pins"]), key=lambda t: -t[2])
            chains = []
            for run in self.runs(main, pts):  # 相邻同网络的电源 / 地引脚先连成一组
                self.terminal_run(main, run)
            for num, x, y, side in pts:  # 先放电源符号与接口标签，再放串联链
                net = self.pins.get(main, {}).get(num)
                if not net or f"{main}.{num}" in self.done_pins:
                    continue
                if not (is_power(net) or is_ground(net)) and self.local2(net):
                    ch = self.chain_from(main, num)
                    if ch:
                        chains.append((num, x, y, side, ch))
                        continue
                stub = None
                if is_ground(net):  # 相邻引脚也是地时错开，避免两个地符号相碰
                    stub = GROUND_STUB
                self.terminal(main, num, x, y, side, stub)
            for num, x, y, side, ch in chains:
                d = -1 if side == "left" else 1
                if not self.place_chain(x, y, d, ch, owner=main):
                    self.terminal(main, num, x, y, side)
            ib = self.part_rect(main, mx, my, 0)
            low = min(r[1] for r in self.d.rects)
            cx, top = ib[0], low - 30
        else:
            cx, top = 0, 0
        # 无芯片的块：以跨块信号为入口，标签 + 串联链
        if not main:
            row_y = 0
            for ref in sorted(refs, key=_natural):
                if ref in self.d.parts or ref in decaps or len(self.geom[ref]["pins"]) != 2:
                    continue
                for num, net in self.pins.get(ref, {}).items():
                    if net and not self.local2(net) and not (is_power(net) or is_ground(net)):
                        out = next(str(p["pinNumber"]) for p in self.geom[ref]["pins"] if str(p["pinNumber"]) != num)
                        chain = [(ref, num, out)] + self.chain_from(ref, out)
                        x0 = LABEL_STUB
                        if self.place_chain(x0 - CHAIN_WIRE, row_y, 1, chain, lead=False):
                            self.terminal(ref, num, *self.pin_pt(ref, num, **dict(zip(("x", "y", "rot"), (
                                self.d.parts[ref]["x"], self.d.parts[ref]["y"], self.d.parts[ref]["rotation"])))))
                            row_y -= 60
                        break
            # 没有跨块信号的串联支路（如 5V → LED → 限流电阻 → 地）：从电源脚起画成一条真实导线链
            for ref in sorted(refs, key=_natural):
                if ref in self.d.parts or ref in decaps or len(self.geom[ref]["pins"]) != 2:
                    continue
                for num, net in self.pins.get(ref, {}).items():
                    out = next(str(p["pinNumber"]) for p in self.geom[ref]["pins"] if str(p["pinNumber"]) != num)
                    if net and is_power(net) and self.local2(self.pins[ref].get(out, "")):
                        chain = [(ref, num, out)] + self.chain_from(ref, out)
                        if self.place_chain(LABEL_STUB - CHAIN_WIRE, row_y, 1, chain, lead=False):
                            self.terminal(ref, num, *self.pin_pt(ref, num, **dict(zip(("x", "y", "rot"), (
                                self.d.parts[ref]["x"], self.d.parts[ref]["y"], self.d.parts[ref]["rotation"])))))
                            row_y -= 60
                        break
            top = min((r[1] for r in self.d.rects), default=0) - 30
        # 去耦电容：一行，竖放，电源朝上、地朝下
        x = cx
        for c in decaps:
            pnum = next(k for k, v in self.pins[c].items() if is_power(v))
            for rot in (90, 270, 0, 180):
                if self.pin_pt(c, pnum, 0, 0, rot)[2] == "top":
                    break
            px, py, _ = self.pin_pt(c, pnum, 0, 0, rot)
            ax, ay = round(x / G) * G - px, round((top - 25) / G) * G - py
            self.commit_part(c, ax, ay, rot)
            for num in self.pins[c]:
                X, Y, side = self.pin_pt(c, num, ax, ay, rot)
                self.terminal(c, num, X, Y, side, stub=10)
            x += 70
        # 已经接好导线的主电路保持为一个整体。只重排独立引出、用标签连接的外围器件。
        core = self.d
        parts = []
        for ref in refs:
            if ref in core.parts:
                continue
            self.d = Draw(name=core.name)
            g = self.geom[ref]
            p0 = g["pins"][0]
            ax, ay = -p0["x"] % G, -p0["y"] % G
            self.commit_part(ref, ax, ay, 0)
            rp = [(str(q["pinNumber"]), ax + q["x"], ay + q["y"], q["side"]) for q in g["pins"]]
            for run in self.runs(ref, rp):
                self.terminal_run(ref, run)
            for num in self.pins.get(ref, {}):
                if f"{ref}.{num}" not in self.done_pins:
                    self.terminal(ref, num, *self.pin_pt(ref, num, ax, ay, 0))
            parts.append(self.d)
        self.d = core
        if parts:
            arrange_detached(core, parts)
        return core


def arrange_detached(core: Draw, parts: list[Draw]) -> None:
    """按符号、引线、标签和电源标志的实际外框选行列。所有对象一起按网格平移。"""
    from math import ceil, floor
    def bounds(d):
        x, y, r, t = d.bounds()
        return floor(x/G)*G, floor(y/G)*G, ceil(r/G)*G, ceil(t/G)*G

    boxes = [bounds(d) for d in parts]
    x, y, r, t = bounds(core) if core.rects else (0, 0, 0, 0)
    space = ceil(GAP / G) * G
    mx, my = (r + space, y - space) if core.rects else (0, 0)
    x0, y0, x1, y1 = REGIONS[0]
    max_w, max_h = x1 - x0 - 2*ZONE_PAD - G, y1 - y0 - 2*ZONE_PAD - ZONE_TITLE - G
    options = []
    for n in range(1, len(parts) + 1):
        cols = [max(b[2] - b[0] for b in boxes[i::n]) for i in range(n)]
        rows = [max(b[3] - b[1] for b in boxes[i:i+n]) for i in range(0, len(parts), n)]
        w, h = sum(cols) + space*(n-1), sum(rows) + space*(len(rows)-1)
        for left, top in ((mx, t), (x, my)):
            width, height = max(r, left + w) - x, t - min(y, top - h)
            overshoot = max(0, width - max_w) + max(0, height - max_h)
            options.append(((overshoot, (width + 2*ZONE_PAD)*(height + 2*ZONE_PAD + ZONE_TITLE),
                             abs(width - height)), left, top, cols, rows))
    _, left, top, cols, rows = min(options, key=lambda item: item[0])
    for i, (d, box) in enumerate(zip(parts, boxes)):
        row, col = divmod(i, len(cols))
        dx = left + sum(cols[:col]) + space*col - box[0]
        dy = top - sum(rows[:row]) - space*row - box[3]
        core.parts.update({ref: dict(p, x=p["x"]+dx, y=p["y"]+dy) for ref, p in d.parts.items()})
        core.rects.extend((a+dx, b+dy, c+dx, e+dy, owner) for a, b, c, e, owner in d.rects)
        core.wires.extend(dict(w, line=[[a+dx, b+dy] for a, b in w["line"]]) for w in d.wires)
        core.flags.extend(dict(f, x=f["x"]+dx, y=f["y"]+dy) for f in d.flags)


def plan_drawing(spec: DesignSpec, geom: dict[str, dict], mode: str = "zones",
                 blocks: list[tuple[str, list[str]]] | None = None) -> dict:
    blocks = blocks or infer_blocks(spec, geom)
    draws = []
    for name, refs in blocks:
        if refs:
            d = Planner(spec, geom, refs, name).plan()
            b = d.bounds()
            draws.append((d, b))
    pages: list[dict] = []

    def new_page(name: str) -> dict:
        pg = {"name": name, "parts": [], "wires": [], "flags": [], "zones": []}
        pages.append(pg)
        return pg

    def put(pg: dict, d: Draw, b: tuple, zx: float, zy: float) -> None:
        ox = round((zx + ZONE_PAD - b[0]) / G) * G
        oy = round((zy + ZONE_PAD - b[1]) / G) * G
        for r, p in d.parts.items():
            pg["parts"].append({"ref": r, "x": p["x"] + ox, "y": p["y"] + oy, "rotation": p["rotation"]})
        for w in d.wires:
            pg["wires"].append({**w, "line": [[x + ox, y + oy] for x, y in w["line"]]})
        for f in d.flags:
            pg["flags"].append({**f, "x": f["x"] + ox, "y": f["y"] + oy})
        for r in d.rects:
            pg.setdefault("rects", []).append((r[0] + ox, r[1] + oy, r[2] + ox, r[3] + oy, f"{d.name}:{r[4]}"))
        zw, zh = zone_dimensions(b)
        zx5, zy5 = round(zx / 5) * 5, round(zy / 5) * 5
        pg["zones"].append({"title": d.name, "x": zx5, "y": zy5, "width": round(zw), "height": round(zh),
                            "titleAt": [zx5 + 8, zy5 + round(zh) - 10]})

    def zone_dimensions(bounds: tuple) -> tuple[float, float]:
        return zone_size(bounds[2] - bounds[0] + G, bounds[3] - bounds[1] + G)

    sized = [(d.name, *zone_dimensions(b)) for d, b in draws]
    active = [(n, refs) for n, refs in blocks if refs]
    for title, positions in functional_sheets(spec, active, sized):
        page = new_page(title)
        for i, x, y in positions:
            d, bounds = draws[i]
            put(page, d, bounds, x, y)
    for pg in pages:
        pg["metrics"] = readability(pg, spec, geom)
    return {"mode": mode, "pages": pages, "blocks": active}


def readability(pg: dict, spec: DesignSpec, geom: dict[str, dict]) -> dict:
    """可读性指标：标签与导线的比例、局部网络是否用导线、导线交叉与穿过器件。"""
    segs = []
    for w in pg["wires"]:
        pts = w["line"]
        segs += [(tuple(pts[i]), tuple(pts[i + 1])) for i in range(len(pts) - 1)]
    crossings = 0
    for i, (a, b) in enumerate(segs):
        for c, e in segs[i + 1:]:
            h1, h2 = a[1] == b[1], c[1] == e[1]
            if h1 == h2:
                continue
            hs, vs = ((a, b), (c, e)) if h1 else ((c, e), (a, b))
            x, y = vs[0][0], hs[0][1]
            if min(hs[0][0], hs[1][0]) < x < max(hs[0][0], hs[1][0]) and min(vs[0][1], vs[1][1]) < y < max(vs[0][1], vs[1][1]):
                crossings += 1
    through = 0
    for p in pg["parts"]:
        if "bodyBBox" not in geom[p["ref"]]:
            continue
        g = rotate_geom({"fullBBox": geom[p["ref"]]["bodyBBox"], "pins": []}, p["rotation"])["fullBBox"]
        box = (p["x"] + g["minX"], p["y"] + g["minY"], p["x"] + g["maxX"], p["y"] + g["maxY"])
        for a, c in segs:
            if a[1] == c[1] and box[1] < a[1] < box[3] and min(a[0], c[0]) < box[2] and max(a[0], c[0]) > box[0]:
                through += 1
            elif a[0] == c[0] and box[0] < a[0] < box[2] and min(a[1], c[1]) < box[3] and max(a[1], c[1]) > box[1]:
                through += 1
    rects = pg.get("rects", [])
    def related(a: str, b: str) -> bool:  # 器件本体与它自己引脚的引出 / 链内导线不算重叠
        ra, rb = a.split(":", 1)[-1], b.split(":", 1)[-1]
        return ra == rb or rb.startswith(ra + ".") or ra.startswith(rb + ".")
    pairs = [(a[4], b[4]) for i, a in enumerate(rects) for b in rects[i + 1:]
             if not related(a[4], b[4]) and overlap(a[:4], b[:4], 0) and not (a[4].endswith(".w") or b[4].endswith(".w"))]
    overlaps = len(pairs)
    labels = sum(1 for w in pg["wires"] if w.get("net"))
    conns = sum(len(v) for v in spec.pins_by_ref().values())
    return {"connections": conns, "wires": len(pg["wires"]) - labels, "labels": labels, "flags": len(pg["flags"]),
            "labelRatio": round(labels / max(1, conns), 2), "crossings": crossings, "wiresThroughParts": through,
            "overlaps": overlaps, "overlapPairs": pairs[:10]}
