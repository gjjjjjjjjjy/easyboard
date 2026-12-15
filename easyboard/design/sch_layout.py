"""原理图排布：按功能块分区（或分页），由符号真实几何计算坐标，避开图框标题栏。

纯函数，不依赖 EDA，便于单元测试。坐标单位与编辑器一致（约 10 mil），Y 轴向上。
旋转按逆时针计（rotation=90：原左侧引脚转到下方）；连线脚本会按放置后的实际几何引出，
即使旋转约定与编辑器不同也不影响连接正确性，只影响美观。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .spec import DesignSpec

# A4 图框（Drawing-Symbol_A4）：标题栏占 x 460–1160、y 10–190
REGIONS = [(30, 210, 1150, 800), (30, 30, 450, 200)]  # (x0, y0, x1, y1)
STUB = 40  # 编辑器把网络名放在引出线中点，40 单位可避开引脚号文字
GRID = 10
GAP = 25
ZONE_PAD = 15
ZONE_TITLE = 20
GROUND_RE = re.compile(r"^(A|D|P)?GND\w*$|^VSS\w*$", re.I)
POWER_RE = re.compile(r"^(\+?\d+V\d*|\d+V\d+|V(CC|DD|BAT|BUS|IN|SYS)\w*|3V3|5V0?)$", re.I)

SIDE_ROT = {"left": "bottom", "bottom": "right", "right": "top", "top": "left"}  # 逆时针 90°


def label_len(net: str) -> float:
    return 5 * len(net) + 6


def is_ground(net: str) -> bool:
    return bool(GROUND_RE.match(net))


def is_power(net: str) -> bool:
    return bool(POWER_RE.match(net)) and not is_ground(net)


def rotate_geom(g: dict, rot: int) -> dict:
    """把 rotation=0 的符号几何按逆时针 rot 度旋转。"""
    pins = [dict(p) for p in g["pins"]]
    bb = dict(g["fullBBox"])
    for _ in range((rot // 90) % 4):
        for p in pins:
            p["x"], p["y"] = -p["y"], p["x"]
            p["side"] = SIDE_ROT.get(p["side"], p["side"])
        bb = {"minX": -bb["maxY"], "maxX": -bb["minY"], "minY": bb["minX"], "maxY": bb["maxX"]}
    return {"fullBBox": bb, "pins": pins}


def footprint(g: dict, pin_nets: dict[str, str]) -> dict:
    """器件在图纸上实际占用的范围（相对锚点）：符号 + 已连接引脚的引出线与网络名 + 位号/值文字。"""
    bb = dict(g["fullBBox"])
    ext = {"left": 0.0, "right": 0.0, "top": 0.0, "bottom": 0.0}
    for p in g["pins"]:
        net = pin_nets.get(str(p["pinNumber"]))
        if net:
            side = p["side"]
            need = STUB + (label_len(net) if side in ("left", "right") else 12)
            ext[side] = max(ext[side], need)
    sides = {p["side"] for p in g["pins"]}
    if sides and sides <= {"top", "bottom"}:  # 竖放的两脚器件：位号和值显示在本体右侧
        ext["right"] = max(ext["right"], 45)
    return {"minX": bb["minX"] - ext["left"], "maxX": bb["maxX"] + ext["right"],
            "minY": bb["minY"] - max(ext["bottom"], 14), "maxY": bb["maxY"] + max(ext["top"], 14)}


@dataclass
class Block:
    name: str
    refs: list[str]
    placements: dict[str, dict] = field(default_factory=dict)  # ref -> {x, y, rotation}（块内相对坐标）
    w: float = 0
    h: float = 0


def infer_blocks(spec: DesignSpec, geom: dict[str, dict]) -> list[tuple[str, list[str]]]:
    pins = spec.pins_by_ref()
    npins = {r: len(geom[r]["pins"]) for r in geom}
    ics = sorted([r for r in pins if npins.get(r, 0) >= 3], key=lambda r: -npins[r])
    decaps = [r for r, p in pins.items() if npins.get(r) == 2 and len(p) == 2
              and any(is_ground(n) for n in p.values()) and any(is_power(n) for n in p.values())]
    net_members: dict[str, list[str]] = {}
    for r, p in pins.items():
        for n in p.values():
            net_members.setdefault(n, []).append(r)
    owner: dict[str, str] = {}
    for ic in ics:  # 沿信号网络（不经过电源、地和其他芯片）收集外围器件
        stack = [ic]
        while stack:
            cur = stack.pop()
            for n in pins[cur].values():
                if is_ground(n) or is_power(n):
                    continue
                for r in net_members[n]:
                    if r not in owner and r not in ics and r not in decaps and r != ic:
                        owner[r] = ic
                        stack.append(r)
    # 滤波电容归入它所服务的芯片（该电源网络上引脚最多的芯片），便于人工审核时在芯片旁一并看到
    for c in decaps:
        pnet = next(n for n in pins[c].values() if is_power(n))
        users = sorted(ics, key=lambda ic: -sum(1 for n in pins[ic].values() if n == pnet))
        if users and any(n == pnet for n in pins[users[0]].values()):
            owner[c] = users[0]
    blocks = [(f"{ic} 及外围电路", [ic] + sorted((r for r, o in owner.items() if o == ic), key=_natural)) for ic in ics]
    loose = [c for c in decaps if c not in owner]
    if loose:
        blocks.append(("电源去耦", sorted(loose, key=_natural)))
    rest = [r for r in pins if r not in ics and r not in owner and r not in decaps]
    if rest:
        blocks.append(("其他", sorted(rest, key=_natural)))
    return blocks


def _natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def layout_block(name: str, refs: list[str], spec: DesignSpec, geom: dict[str, dict]) -> Block:
    pins = spec.pins_by_ref()
    b = Block(name, refs)
    main = max(refs, key=lambda r: len(geom[r]["pins"])) if refs else None
    main = main if main and len(geom[main]["pins"]) >= 3 else None

    def place(ref: str) -> tuple[int, dict, dict]:
        g0, p = geom[ref], pins.get(ref, {})
        rot = 0
        if len(g0["pins"]) == 2:
            gnd = [q for q in g0["pins"] if is_ground(p.get(str(q["pinNumber"]), ""))]
            if gnd:  # 去耦 / 下拉：竖放，接地脚朝下
                rot = 90 if gnd[0]["side"] == "left" else 270
        g = rotate_geom(g0, rot)
        return rot, g, footprint(g, p)

    x_cursor = 0.0
    if main:
        rot, g, fp = place(main)
        b.placements[main] = {"x": -fp["minX"], "y": -fp["minY"], "rotation": rot, "pin0": (g["pins"][0]["x"], g["pins"][0]["y"])}
        b.w, b.h = fp["maxX"] - fp["minX"], fp["maxY"] - fp["minY"]
        x_cursor = b.w + GAP
    pins_all = spec.pins_by_ref()
    is_decap = lambda r: len(geom[r]["pins"]) == 2 and any(is_ground(n) for n in pins_all.get(r, {}).values()) \
        and any(is_power(n) for n in pins_all.get(r, {}).values())
    decaps = sorted((r for r in refs if r != main and is_decap(r)), key=_natural)
    others = decaps + [r for r in refs if r != main and r not in decaps]  # 滤波电容排第一行，其余外围器件在下
    if others:
        fps = {r: place(r) for r in others}
        cw = max(f[2]["maxX"] - f[2]["minX"] for f in fps.values()) + GAP
        ch = max(f[2]["maxY"] - f[2]["minY"] for f in fps.values()) + GAP
        cols = max(1, min(len(others), max(len(decaps), 2 if main else 4)))
        rows = math.ceil(len(others) / cols)
        top = max(b.h, rows * ch)
        for i, r in enumerate(others):
            rot, g, fp = fps[r]
            cx = x_cursor + (i % cols) * cw + cw / 2
            cy = top - (i // cols) * ch - ch / 2
            b.placements[r] = {"x": cx - (fp["minX"] + fp["maxX"]) / 2, "y": cy - (fp["minY"] + fp["maxY"]) / 2, "rotation": rot,
                               "pin0": (g["pins"][0]["x"], g["pins"][0]["y"])}
        main_h = b.h
        b.w = x_cursor + cols * cw - GAP
        b.h = top
        if main and top > main_h:  # 主芯片与外围顶部对齐
            b.placements[main]["y"] += top - main_h
    return b


def _validate_sizes(zones):
    x0, y0, x1, y1 = REGIONS[0]
    w, h = x1 - x0, y1 - y0
    oversized = [f"「{name}」占用 {width:g} × {height:g}" for name, width, height in zones
                 if width > w or height > h]
    if oversized:
        raise ValueError(f"功能块{'、'.join(oversized)}，A4 主区域为 {w} × {h}。请拆分功能块。")


def _vacancies(free, box):
    """扣掉已放的矩形及间距。保留横、纵两种余地，后续小块可以回填。"""
    left, bottom, right, top = box
    remaining = set()
    for x, y, r, t in free:
        if r <= left or x >= right or t <= bottom or y >= top:
            remaining.add((x, y, r, t))
            continue
        if x < left:
            remaining.add((x, y, left, t))
        if y < bottom:
            remaining.add((x, y, r, bottom))
        if r > right:
            remaining.add((right, y, r, t))
        if t > top:
            remaining.add((x, top, r, t))
    return sorted((a for a in remaining
                   if not any(a != b and b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2] and b[3] >= a[3]
                              for b in remaining)), key=lambda a: (-a[3], a[0], a[1], a[2]))


def _positions(sizes, order):
    free = [[rect] for rect in REGIONS]
    placed = {}
    for i in order:
        _, w, h = sizes[i]
        for j, region in enumerate(free):
            for x, y, r, t in region:
                if x + w <= r and t - h >= y:
                    placed[i] = (x, t - h)
                    free[j] = _vacancies(region, (x - GAP, t - h - GAP, x + w + GAP, t + GAP))
                    break
            if i in placed:
                break
    return placed


def pack_zones(zones, *, separate_pages=False):
    """按阅读顺序划分连续的图页。尺寸只决定几何摆放和续页。"""
    zones = list(zones)
    _validate_sizes(zones)
    x0, y0, x1, y1 = REGIONS[0]
    if separate_pages:
        for i, (_, w, h) in enumerate(zones):
            yield i, (x0 + x1 - w) / 2, (y0 + y1 - h) / 2
        return
    # 在可放下的连续区间里比较页数、单框页数量。只在同一页内按面积尝试换位。
    n = len(zones)
    best = {n: (0, 0)}
    layout = {}
    capacity = sum((r - x) * (t - y) for x, y, r, t in REGIONS)
    for i in range(n - 1, -1, -1):
        area = 0
        for end in range(i + 1, n + 1):
            _, w, h = zones[end - 1]
            area += w * h
            if area > capacity:
                break
            order = range(i, end)
            options = [order, sorted(order, key=lambda k: -zones[k][1] * zones[k][2])]
            for sequence in options:
                placed = _positions(zones, sequence)
                if len(placed) == len(order):
                    cost = (best[end][0] + 1, best[end][1] + int(len(order) == 1))
                    if i not in best or cost <= best[i]:
                        best[i] = cost
                        layout[i] = [placed[k] for k in order]
                    break
    page = i = 0
    while i < n:
        for x, y in layout[i]:
            yield page, x, y
        i += len(layout[i])
        page += 1


def zone_size(width, height):
    """绘框使用 5 单位网格，排页时使用同一外框尺寸。"""
    return (math.ceil((width + 2 * ZONE_PAD) / 5) * 5,
            math.ceil((height + 2 * ZONE_PAD + ZONE_TITLE) / 5) * 5)


def functional_sheets(spec, blocks, sizes):
    """块名只作框标题。按模型指定的 sheet 合页，未命名的块交给排版。"""
    groups = {}
    for i, (_, refs) in enumerate(blocks):
        groups.setdefault(spec.sheet_by_ref.get(refs[0], ""), []).append(i)
    names = set(groups)
    number = 0
    for group, indices in groups.items():
        pages = {}
        for i, (page, x, y) in zip(indices, pack_zones(sizes[k] for k in indices)):
            pages.setdefault(page, []).append((i, x, y))
        for part, positions in enumerate(pages.values(), 1):
            if group and part == 1:
                name = group
            else:
                prefix = f"{group} · " if group else "P"
                suffix = part if group else number + 1
                while f"{prefix}{suffix}" in names:
                    suffix += 1
                name = f"{prefix}{suffix}"
                names.add(name)
                if not group:
                    number = suffix
            yield name, positions


def plan_schematic(spec: DesignSpec, geom: dict[str, dict], mode: str = "zones",
                   blocks: list[tuple[str, list[str]]] | None = None) -> dict:
    """返回 {pages: [{name, parts: [{ref,x,y,rotation}], zones: [{title,x,y,width,height}]}], blocks: [...]}"""
    blocks = blocks or infer_blocks(spec, geom)
    laid = [layout_block(n, refs, spec, geom) for n, refs in blocks if refs]
    pages: list[dict] = []

    def new_page(name: str) -> dict:
        pg = {"name": name, "parts": [], "zones": []}
        pages.append(pg)
        return pg

    def put(pg: dict, blk: Block, ox: float, oy: float) -> None:
        zx, zy = ox, oy
        for r, p in blk.placements.items():
            px, py = p.get("pin0", (0, 0))
            x = round((zx + ZONE_PAD + p["x"] + px) / GRID) * GRID - px  # 引脚连接点落在网格上
            y = round((zy + ZONE_PAD + p["y"] + py) / GRID) * GRID - py
            pg["parts"].append({"ref": r, "x": x, "y": y, "rotation": p["rotation"]})
        zx, zy = round(zx / 5) * 5, round(zy / 5) * 5
        pg["zones"].append({"title": blk.name, "x": zx, "y": zy,
                            "width": zone_size(blk.w, blk.h)[0], "height": zone_size(blk.w, blk.h)[1],
                            "titleAt": [round(zx + 8), round(zy + blk.h + 2 * ZONE_PAD + ZONE_TITLE / 2)]})

    sized = [(b.name, *zone_size(b.w, b.h)) for b in laid]
    for title, positions in functional_sheets(spec, [(b.name, b.refs) for b in laid], sized):
        page = new_page(title)
        for i, x, y in positions:
            put(page, laid[i], x, y)
    return {"mode": mode, "pages": pages, "blocks": [(b.name, b.refs) for b in laid]}
