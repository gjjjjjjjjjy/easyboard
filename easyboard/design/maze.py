"""固定布线脚本 · 网格寻路（R8）：形状与出线都连不上的电源主干 / 电源入口，在完整障碍物模型上用 A* 找一条路。单位 mil。

为什么需要：直连脚本的候选形状（直线、45°、倒角 L、出线 + 形状）只有两三段，紧凑板上电源入口常要绕开
相邻器件（如 USB-C 的 VBUS 出线后要先下行、再横走、再接入电容，避开电容自己的地焊盘），两三段的形状表达不了；
交给编辑器布线引擎又会在连接器焊盘里落过孔、压进它看不到的槽孔（2026-12-07，ch340-usb3v3）。

规则：
  · 网格以起点焊盘中心为原点，步距 PITCH；只走横、竖与 45°。
  · 每个格点要求以「线宽一半 + 间距」为半径不碰其他网络的焊盘、走线、过孔，也不碰任何槽孔，离板边 ≥ EDGE；
    障碍物与 direct_route.Obstacles 是同一份（同一套间距规则）。
  · 代价：长度 + 每次转向 BEND；相邻步的转向至多 45°，斜走按 DIAG 倍计，只在拐角处出现短斜段；
    连续斜走不超过 DIAG_LIMIT（1 mm，「不用长斜线」），这个限制放在搜索状态里，而不是搜完再拒。
    离开斜段时计入倒角长度不足的代价，优先选至少一倍线宽、且不少于 15 mil 的斜段。实际间距约束始终生效。
  · 终点为目标焊盘铜皮内的任一格点（走线在对方焊盘内结束，与 R2 的近似对齐相同）。
  · 得到的折线合并共线段后，再用 Obstacles.clear 按真实几何复核一遍；斜段长于 DIAG_LIMIT 不用。
同样的输入（焊盘、障碍、起止点）得到同样的路径：邻点顺序固定，平局按 (f, g, 坐标, 方向) 取最小。
"""
from __future__ import annotations

import heapq
import math

PITCH = 5.0
MARGIN = 250.0          # 搜索范围：起止点外接框四周外扩
BEND = 12.0             # 每 45° 转向的代价（mil 当量）
DIAG = 1.6              # 斜走的长度倍数（让斜段只用于拐角）
BEVEL_COST = 2.0        # 倒角长度每缺 1 mil 的代价
MAX_EXPAND = 400000
SPREAD = 10.0           # 离其他网络铜在「间距 + SPREAD」以内的格点加代价：有空间时走线自然拉开，不贴在一起
NEAR_COST = 2.0         # 贴近格点每步的附加代价（mil 当量）：长距离贴着走才值得多拐弯

DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def _blocked_grid(obs, net: str, hw: float, x0: float, y0: float, nx: int, ny: int, pitch: float,
                  clear: float, edge: float, slot_clear: float) -> bytearray:
    from .direct_route import _pt_seg
    from .slots import slot_box
    g = bytearray(nx * ny)

    def mark_box(bx0, by0, bx1, by1, r):
        """把与矩形距离 < r 的格点标为障碍。"""
        i0, i1 = max(0, int(math.floor((bx0 - r - x0) / pitch))), min(nx - 1, int(math.ceil((bx1 + r - x0) / pitch)))
        j0, j1 = max(0, int(math.floor((by0 - r - y0) / pitch))), min(ny - 1, int(math.ceil((by1 + r - y0) / pitch)))
        for j in range(j0, j1 + 1):
            y = y0 + j * pitch
            dy = max(by0 - y, 0, y - by1)
            for i in range(i0, i1 + 1):
                x = x0 + i * pitch
                dx = max(bx0 - x, 0, x - bx1)
                if dx * dx + dy * dy < r * r:
                    g[j * nx + i] = 1

    def mark_seg(a, b, r):
        i0, i1 = max(0, int(math.floor((min(a[0], b[0]) - r - x0) / pitch))), min(nx - 1, int(math.ceil((max(a[0], b[0]) + r - x0) / pitch)))
        j0, j1 = max(0, int(math.floor((min(a[1], b[1]) - r - y0) / pitch))), min(ny - 1, int(math.ceil((max(a[1], b[1]) + r - y0) / pitch)))
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                if _pt_seg((x0 + i * pitch, y0 + j * pitch), a, b) < r:
                    g[j * nx + i] = 1

    for box, n in obs.pads:
        if n != net:
            mark_box(*box, clear + hw)
    for c, r, n in obs.vias:
        if n != net:
            mark_box(c[0], c[1], c[0], c[1], clear + hw + r)
    for a, b, hw2, n in obs.tracks:
        if n != net:
            mark_seg(a, b, clear + hw + hw2)
    for sh in obs.slots:
        if sh["kind"] == "circle":
            mark_box(sh["c"][0], sh["c"][1], sh["c"][0], sh["c"][1], sh["r"] + slot_clear + hw)
        else:
            mark_box(*slot_box(sh), slot_clear + hw)
    lim = edge + hw
    for j in range(ny):
        y = y0 + j * pitch
        for i in range(nx):
            x = x0 + i * pitch
            if x < lim or y < lim or x > obs.w - lim or y > obs.h - lim:
                g[j * nx + i] = 1
    return g


NECK_ZONE = 60.0       # 窄盘起点到恢复主干宽度的最大走线长度（mil）


def _box_d(p, b) -> float:
    return math.hypot(max(b[0] - p[0], 0, p[0] - b[2]), max(b[1] - p[1], 0, p[1] - b[3]))


def _branch_start(points: list[tuple], source_segments: list[tuple]) -> tuple[int, tuple]:
    """从终点回查路线上最后碰到的同网中心线，包括两个格点之间的交点。"""
    from .direct_route import _pt_seg
    for index in range(len(points) - 2, -1, -1):
        a, b = points[index:index + 2]
        dx, dy = b[0] - a[0], b[1] - a[1]
        hits = []
        for start, end in source_segments:
            vx, vy = end[0] - start[0], end[1] - start[1]
            rx, ry = start[0] - a[0], start[1] - a[1]
            cross = dx * vy - dy * vx
            if abs(cross) > 1e-6:
                t = (rx * vy - ry * vx) / cross
                u = (rx * dy - ry * dx) / cross
                if 0 <= t < 1 and 0 <= u <= 1:
                    hits.append(t)
            else:
                if _pt_seg(a, start, end) <= 0.001:
                    hits.append(0.0)
                for p in (start, end):
                    distance = dx * dx + dy * dy
                    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / distance
                    if 0 <= t < 1 and _pt_seg(p, a, b) <= 0.001:
                        hits.append(t)
        if hits:
            t = max(hits)
            point = (round(a[0] + t * dx, 3), round(a[1] + t * dy, 3))
            if point != b:
                return index, point
    return 0, points[0]


def route(obs, net: str, a: tuple, b: tuple, box_b: tuple, width: float, pitch: float = PITCH,
          margin: float = MARGIN, targets: list[dict] | None = None, neck: float | None = None,
          launch_box: tuple | None = None, source_segments: list[tuple] | None = None) -> list[tuple] | None:
    """从焊盘中心 a 找路到目标；返回 [(点列, 线宽), ...]（按收窄 / 正常线宽分段，已合并共线段、已复核），找不到返回 None。
    targets：终点集合，{"box": 焊盘外框} 或 {"seg": (起点, 终点, 半宽)}——可以接到对方那一组已布好的同网络走线上；缺省为 box_b。
    launch_box 是出线焊盘。只在其短引线的连续起始段允许使用 neck。
    source_segments：起点已经接通的同层走线，新支路从最后一个共用的中心线交点起画。"""
    from .direct_route import CLEAR, DIAG_LIMIT, EDGE, _diag, _pt_seg, _turn_exceeds_45
    from .slots import SLOT_CLEAR
    hw = width / 2
    targets = targets or [{"box": box_b}]
    ext = [t["box"] for t in targets if "box" in t] + [(min(t["seg"][0][0], t["seg"][1][0]), min(t["seg"][0][1], t["seg"][1][1]),
                                                       max(t["seg"][0][0], t["seg"][1][0]), max(t["seg"][0][1], t["seg"][1][1]))
                                                      for t in targets if "seg" in t]
    lo_x = min([a[0]] + [e[0] for e in ext]) - margin
    hi_x = max([a[0]] + [e[2] for e in ext]) + margin
    lo_y = min([a[1]] + [e[1] for e in ext]) - margin
    hi_y = max([a[1]] + [e[3] for e in ext]) + margin
    # 网格对齐起点：起点正好落在格点上
    i_a = int(math.floor((a[0] - max(lo_x, 0)) / pitch))
    j_a = int(math.floor((a[1] - max(lo_y, 0)) / pitch))
    x0, y0 = a[0] - i_a * pitch, a[1] - j_a * pitch
    nx = int((min(hi_x, obs.w) - x0) / pitch) + 1
    ny = int((min(hi_y, obs.h) - y0) / pitch) + 1
    if nx <= 1 or ny <= 1:
        return None
    g_full = _blocked_grid(obs, net, hw, x0, y0, nx, ny, pitch, CLEAR, EDGE, SLOT_CLEAR)
    near = _blocked_grid(obs, net, hw, x0, y0, nx, ny, pitch, CLEAR + SPREAD, EDGE, SLOT_CLEAR + SPREAD)
    use_neck = bool(neck and neck < width and launch_box and g_full[j_a * nx + i_a])
    if use_neck:
        g_neck = _blocked_grid(obs, net, neck / 2, x0, y0, nx, ny, pitch, CLEAR, EDGE, SLOT_CLEAR)
        zone = bytearray(nx * ny)
        for j in range(ny):
            for i in range(nx):
                if _box_d((x0 + i * pitch, y0 + j * pitch), launch_box) <= NECK_ZONE:
                    zone[j * nx + i] = 1
        g = bytearray(g_neck[k] if zone[k] else g_full[k] for k in range(nx * ny))
    else:
        zone = bytearray(nx * ny)
        g = g_full
    start = (i_a, j_a)
    g[j_a * nx + i_a] = 0   # 起点在自己的焊盘里
    goal = set()
    goal_feet: dict[tuple, tuple] = {}
    for t in targets:
        for j in range(ny):
            y = y0 + j * pitch
            for i in range(nx):
                x = x0 + i * pitch
                hw_here = (neck / 2) if (use_neck and zone[j * nx + i]) else hw
                if "box" in t:
                    bx = t["box"]
                    ok = bx[0] + hw_here <= x <= bx[2] - hw_here and bx[1] + hw_here <= y <= bx[3] - hw_here
                else:   # 接到已有走线：末段垂直接入已有走线的中心（T 形）
                    sa, sb, shw = t["seg"]
                    ddx, ddy = sb[0] - sa[0], sb[1] - sa[1]
                    l2 = ddx * ddx + ddy * ddy
                    tt = ((x - sa[0]) * ddx + (y - sa[1]) * ddy) / l2 if l2 else -1
                    ok = 0.0 < tt < 1.0 and _pt_seg((x, y), sa, sb) <= shw
                if ok:
                    cell = (i, j)
                    if "box" in t:
                        goal_feet.pop(cell, None)
                    elif cell not in goal:
                        goal_feet[cell] = (round(sa[0] + tt * ddx, 3), round(sa[1] + tt * ddy, 3))
                    goal.add(cell)
                    g[j * nx + i] = 0
    if not goal:   # 焊盘比线窄：终点取离中心最近的格点
        i_b, j_b = round((b[0] - x0) / pitch), round((b[1] - y0) / pitch)
        if not (0 <= i_b < nx and 0 <= j_b < ny):
            return None
        goal.add((i_b, j_b))
        g[j_b * nx + i_b] = 0
    gi0, gi1 = min(p[0] for p in goal), max(p[0] for p in goal)
    gj0, gj1 = min(p[1] for p in goal), max(p[1] for p in goal)

    def h(i, j):   # 到终点集合外接框的八方向距离（可采纳）
        dx, dy = max(gi0 - i, 0, i - gi1), max(gj0 - j, 0, j - gj1)
        return pitch * (max(dx, dy) - min(dx, dy) + min(dx, dy) * math.sqrt(2))

    def can_finish(i, j, direction):
        cell = (i, j)
        if cell not in goal:
            return False
        foot = goal_feet.get(cell)
        if foot is None or direction < 0:
            return True
        point = (x0 + i * pitch, y0 + j * pitch)
        di, dj = DIRS[direction]
        previous = (point[0] - di * pitch, point[1] - dj * pitch)
        return math.dist(point, foot) <= 0.01 or not _turn_exceeds_45(previous, point, foot)

    diag_step = pitch * math.sqrt(2)
    preferred_bevel = min(DIAG_LIMIT, max(15.0, width))
    max_run = max(1, int(DIAG_LIMIT / diag_step))   # 连续斜走的最多步数
    best = {(start, -1, 0): 0.0}
    prev = {}
    heap = [(h(*start), 0.0, start[0], start[1], -1, 0)]
    expanded = 0
    end_state = None
    while heap:
        f, gc, i, j, d, run = heapq.heappop(heap)
        if gc > best.get(((i, j), d, run), math.inf) + 1e-9:
            continue
        if can_finish(i, j, d):
            end_state = ((i, j), d, run)
            break
        expanded += 1
        if expanded > MAX_EXPAND:
            return None
        for k, (di, dj) in enumerate(DIRS):
            ni, nj = i + di, j + dj
            if not (0 <= ni < nx and 0 <= nj < ny) or g[nj * nx + ni]:
                continue
            diag = bool(di and dj)
            if diag and (g[j * nx + ni] or g[nj * nx + i]):   # 斜走不切障碍的角：两个正交邻格都要空
                continue
            nrun = run + 1 if diag and d == k else (1 if diag else 0)
            if nrun > max_run:
                continue
            if d >= 0:
                turn = min((k - d) % 8, (d - k) % 8)
                if turn > 1:          # 一次最多转 45°，直角用斜段过渡
                    continue
            else:
                turn = 0
            step = DIAG * diag_step if diag else pitch
            bevel = BEVEL_COST * max(0.0, preferred_bevel - run * diag_step) if run and not diag else 0.0
            ng = gc + step + BEND * turn + bevel + (NEAR_COST if near[nj * nx + ni] and (ni, nj) not in goal else 0.0)
            key = ((ni, nj), k, nrun)
            if ng < best.get(key, math.inf) - 1e-9:
                best[key] = ng
                prev[key] = ((i, j), d, run)
                heapq.heappush(heap, (ng + h(ni, nj), ng, ni, nj, k, nrun))
    if end_state is None:
        return None
    cells = []
    s_ = end_state
    while True:
        cells.append(s_[0])
        if s_ not in prev:
            break
        s_ = prev[s_]
    cells.reverse()

    def simplify(pts):
        out = [pts[0]]
        for q in pts[1:]:
            if len(out) >= 2:
                (x1, y1), (x2, y2) = out[-2], out[-1]
                if abs((x2 - x1) * (q[1] - y2) - (y2 - y1) * (q[0] - x2)) < 1e-6:   # 共线：延长上一段
                    out[-1] = q
                    continue
            out.append(q)
        return out

    pts = [(round(x0 + i * pitch, 3), round(y0 + j * pitch, 3)) for i, j in cells]
    source = pts[0] = (round(a[0], 3), round(a[1], 3))
    if source_segments:
        split, entry = _branch_start(pts, source_segments)
        pts, cells = pts[split:], cells[split:]
        pts[0] = entry
    end_cell = cells[-1]
    foot = goal_feet.get(end_cell)
    if foot is not None and math.dist(foot, pts[-1]) > 0.01:
        pts.append(foot)
    path = simplify(pts)
    if _diag(path) > DIAG_LIMIT:
        return None
    # 优先整条等宽。仅当窄盘确实挤不出全宽时，从实际出线端寻找最短可行过渡。
    # 已接到已有走线的支路和绕行后重入焊盘区的部分都按干线宽度复核。
    if obs.clear(net, path, width) is None:
        return [(path, width)]
    if not use_neck or pts[0] != source:
        return None
    distance = 0.0
    for index, (p, q) in enumerate(zip(pts, pts[1:]), start=1):
        distance += math.dist(p, q)
        if distance > NECK_ZONE:
            return None
        if obs.clear(net, [p, q], neck) is not None:
            return None
        if index == len(pts) - 1:
            return [(path, neck)]
        trunk = simplify(pts[index:])
        if obs.clear(net, trunk, width) is None:
            stub = simplify(pts[:index+1])
            if obs.clear(net, stub, neck) is None:
                return [(stub, neck), (trunk, width)]
    return None
