"""检查各层走线，合并编辑器补线产生的短台阶。坐标单位为 mil。"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from itertools import pairwise

from .netclass import net_kind
from .direct_route import Obstacles, _pt_seg, pad_box, seg_rect, seg_seg, verify_kept

POSITION_TOL = 0.01  # 编辑器内部坐标与 API 读回的舍入误差


def native_lands(records, footprints):
    """从实际焊盘 ID 恢复原生端点。板文件可能没有封装库，单列缺失数。"""
    fp_ids = {a["parentId"]: a["value"] for a in records["ATTR"].values() if a["key"] == "Footprint"}
    pads = defaultdict(list)
    missing = 0
    for key, row in records["PAD_NET"].items():
        _, ref, num, pad_id = json.loads(key)
        if ref not in fp_ids or fp_ids[ref] not in footprints:
            missing += 1
            continue
        fp = footprints[fp_ids[ref]]
        if pad_id not in fp["PAD"] or len(fp["CANVAS"]) != 1:
            missing += 1
            continue
        p = fp["PAD"][pad_id]
        shape = p["defaultPad"]
        part = records["COMPONENT"][ref]
        if (shape["padType"] not in ("RECT", "ELLIPSE", "OVAL")
                or p["layerId"] not in (1, 2, 12) or part["layerId"] not in (1, 2)):
            missing += 1
            continue
        canvas, = fp["CANVAS"].values()
        # 在封装原点镜像背面焊盘，再按器件角度旋转到板坐标。
        side = 1 if part["layerId"] == 1 else -1
        angle = math.radians(part["angle"])
        local = complex(p["centerX"] - canvas["originX"], side * (p["centerY"] - canvas["originY"]))
        center = complex(part["x"], part["y"]) + local * complex(math.cos(angle), math.sin(angle))
        layer = p["layerId"]
        if side == -1 and layer in (1, 2):
            layer = 3 - layer
        pads[ref].append(dict(num=num, net=row["padNet"], x=center.real, y=center.imag,
                              shape=shape["padType"], w=shape["width"], h=shape["height"],
                              rot=part["angle"] + side * p["padAngle"], layer=layer, tht=layer == 12))
    return {ref: dict(pads=lands) for ref, lands in pads.items()}, missing


def _ends(line):
    return (line["x0"], line["y0"]), (line["x1"], line["y1"])


def _node(point):
    return tuple(round(v, 3) for v in point)


def _chains(lines, *, cycles=False):
    """按端点串起走线。在分支和端头断开，检查时也走访独立闭环。"""
    edges = [tuple(map(_node, _ends(line))) for line in lines]
    links = defaultdict(list)
    for index, (a, b) in enumerate(edges):
        links[a].append(index)
        links[b].append(index)
    seen = set()
    starts = [p for p in links if len(links[p]) != 2]
    if cycles:
        starts.extend(p for p in links if len(links[p]) == 2)
    for start in starts:
        adjacent = links[start]
        for index in adjacent:
            point = start
            points, run = [point], []
            while index not in seen:
                seen.add(index)
                run.append(lines[index])
                a, b = edges[index]
                point = b if point == a else a
                points.append(point)
                if len(links[point]) != 2:
                    break
                first, second = links[point]
                index = second if index == first else first
            if run:
                if cycles and points[0] == points[-1] and len(adjacent) == 2:
                    # 从最宽段起步，再访问起点一次以检查跨首尾的转角及线宽恢复。
                    k = max(range(len(run)), key=lambda i: run[i]["width"])
                    run = run[k:] + run[:k]
                    points = points[k:-1] + points[:k]
                    run.append(run[0])
                    points.extend(points[:2])
                yield points, run


def _land_contains(pad, x, y):
    """判定中心线节点是否实际落在盘内；椭圆、长圆不能套矩形。"""
    dx, dy = x - pad["x"], y - pad["y"]
    theta = math.radians(pad.get("rot", 0))
    c, s = math.cos(theta), math.sin(theta)
    u, v = abs(c * dx + s * dy), abs(c * dy - s * dx)
    a, b = pad["w"] / 2, pad["h"] / 2
    shape = pad.get("shape", "RECT")
    if shape == "ELLIPSE":
        return (u / (a + POSITION_TOL)) ** 2 + (v / (b + POSITION_TOL)) ** 2 <= 1
    if shape == "OVAL":
        r = min(a, b)
        return math.hypot(max(0, u - a + r), max(0, v - b + r)) <= r + POSITION_TOL
    return u <= a + POSITION_TOL and v <= b + POSITION_TOL


def _power_spans(points, chain, terminal, branch):
    """按同层直线段算等宽段的长宽比。按几何定位，不把覆铜分流或孔阻折成线宽。"""
    # _chains 为检查首尾转角会重访第一段，估算长度只计一次。
    count = len(chain)
    if count > 1 and chain[-1] is chain[0]:
        count -= 1
    start, length = 0, 0.0
    for i in range(count):
        line = chain[i]
        p = points[i + 1]
        width = line["width"]
        length += math.dist(points[i], p)
        if i + 1 < count:
            nxt = chain[i + 1]
            if width == nxt["width"] and not terminal(p) and not branch(p, line, nxt):
                continue
        if length > 0:
            yield dict(net=line["net"], layer=line["layer"], startMil=points[start], endMil=p,
                       widthMil=width, lengthMm=round(length * .0254, 5), squares=round(length / width, 3))
        start, length = i + 1, 0.0


def _local_turns(result, net, layer, bends, closed):
    """在连续裸线段上复核组合折角和离开后回到原轴的凸起。只量几何，不推断用途。"""
    count = len(bends)
    if closed:
        bends = bends + bends
    for i, (a, axis, angle, width) in enumerate(bends[:count]):
        item = dict(net=net, layer=layer, atMil=a)
        if i + 1 < len(bends):
            b, _, turn, _ = bends[i + 1]
            run = math.dist(a, b)
            if (angle * turn > 0 and max(abs(angle), abs(turn)) < 89.9
                    and abs(angle + turn) >= 89.9 and 0 < run < width):
                result["shortChamfers"].append(dict(item, endMil=b, turnDeg=round(abs(angle + turn), 2),
                                                    spanMil=round(run, 4), widthMil=width))
        # 以进入方向为局部横轴。一次上升再下降，回到同向原直线。排除换道和折返形路径。
        side = math.copysign(1, angle)
        x = y = height = length = 0.0
        descending = False
        for j in range(i + 1, min(i + count, len(bends))):
            b, incoming, turn, _ = bends[j]
            z = (complex(*b) - complex(*a)) / axis
            offset = z.imag * side
            if z.real < x - POSITION_TOL or offset < -POSITION_TOL:
                break
            if descending and offset > y + POSITION_TOL:
                break
            descending = descending or offset < y - POSITION_TOL
            length += math.hypot(z.real - x, offset - y)
            x, y = z.real, offset
            height = max(height, y)
            if y <= POSITION_TOL:
                outgoing = incoming * complex(math.cos(math.radians(turn)), math.sin(math.radians(turn)))
                if height > POSITION_TOL and x > 0 and abs(outgoing - axis) < .001:
                    result["inlineBumps"].append(dict(item, endMil=b, heightMil=round(height, 4),
                                                      addedMm=round((length - x) * .0254, 5)))
                break


def trace_review(routed, pads, origin=(0, 0), *, net_props=None):
    """逐网逐层查串联直角和宽窄宽。等长、差分和手工线同样检查，实际改法交给设计者。"""
    groups, lands, holes = defaultdict(list), defaultdict(list), defaultdict(list)
    for line in routed["lines"]:
        if line["net"]:
            groups[line["net"], line["layer"]].append(line)
    for part in pads.values():
        for pad in part["pads"]:
            lands[pad["net"]].append(pad)
    for via in routed["vias"]:
        holes[via["net"]].append(via)

    result = {"rightAngles": [], "acuteAngles": [], "shortChamfers": [], "inlineBumps": [],
              "necks": [], "widthChanges": [], "vias": {n: len(v) for n, v in holes.items()}}
    # 每条电源只展示长宽比最大的等宽段，避免短引线掩盖整条细长供电线。
    props = {} if net_props is None else net_props
    spans = {}
    for (net, layer), lines in groups.items():
        # 原生板没有规格时，电源开关的使能、状态与采样信号也常带电源前缀。
        power = net_kind(net, props) == "power"
        if net not in props and net.upper().endswith(("_EN", "_EN_N", "_PG", "_PGOOD", "_FLT", "_FAULT", "_SENSE")):
            power = False

        def terminal(p):
            if any(math.dist(p, (v["x"], v["y"])) <= v["d"] / 2 + POSITION_TOL for v in holes[net]):
                return True
            return any((d.get("tht") or d.get("layer", 1) in (12, layer))
                       and _land_contains(d, p[0] - origin[0], p[1] - origin[1]) for d in lands[net])

        # T 形接点可能落在另一段中间，编辑器没有将横线一分为二。
        def branch(p, left, right):
            return any(l is not left and l is not right and _pt_seg(p, *_ends(l)) <= POSITION_TOL
                       for l in lines)

        for points, chain in _chains(lines, cycles=True):
            if power:
                for span in _power_spans(points, chain, terminal, branch):
                    if net not in spans or span["squares"] > spans[net]["squares"]:
                        spans[net] = span
            stretches = [[]]
            decrease = None
            for i, (left, right) in enumerate(pairwise(chain), start=1):
                a, p, b = points[i-1:i+2]
                if terminal(p) or branch(p, left, right):
                    stretches.append([])
                    decrease = None
                    continue
                item = dict(net=net, layer=layer, atMil=p)
                w0, w1 = left["width"], right["width"]
                u, v = complex(*p) - complex(*a), complex(*b) - complex(*p)
                if u and v:
                    z = v / u
                    turn = math.degrees(math.atan2(z.imag, z.real))
                    if abs(turn) > .06:
                        stretches[-1].append((p, u / abs(u), turn, w1))
                    if abs(z.real) <= .001 * abs(z):
                        result["rightAngles"].append(item)
                    elif z.real < 0:
                        result["acuteAngles"].append(dict(item, insideDeg=round(180 - abs(turn), 2)))
                if abs(w1 - w0) <= POSITION_TOL:
                    continue
                result["widthChanges"].append(dict(item, widthsMil=[w0, w1]))
                if w0 > w1:
                    if decrease is None:
                        decrease = i, w0
                elif decrease is not None:
                    begin, first = decrease
                    result["necks"].append(dict(item, startMil=points[begin], widthsMil=[first, w0, w1]))
                    decrease = None
            closed = len(chain) > 1 and chain[0] is chain[-1]
            if closed and len(stretches) > 1:
                stretches[0] = stretches.pop() + stretches[0]
                closed = False
            for bends in stretches:
                _local_turns(result, net, layer, bends, closed)
    result["powerSpans"] = sorted(spans.values(), key=lambda s: (-s["squares"], s["net"]))
    return result


def trace_summary(review, before=None):
    """短摘要只列变化及最先排查的位置，完整位置留在结构化结果中。"""
    fields = []
    for key, name in (("rightAngles", "串联直角"), ("acuteAngles", "锐角"),
                      ("shortChamfers", "短倒角"), ("inlineBumps", "同轴凸起待核"),
                      ("necks", "中途收窄"), ("widthChanges", "同层线宽变化")):
        rows = review[key]
        delta = f"{len(before[key])}→" if before is not None else ""
        fields.append(f"{name} {delta}{len(rows)}")
        if rows and key != "widthChanges":
            ex = rows[0]
            fields.append(f"{ex['net']} 层 ID {ex['layer']} {ex['atMil']} mil")
    if before is not None:
        delta = {n: review["vias"].get(n, 0) - before["vias"].get(n, 0)
                 for n in sorted(set(before["vias"]) | set(review["vias"]))}
        changes = [f"{name} {count:+d}" for name, count in delta.items() if count]
        if changes:
            fields.append(f"过孔变化 {len(changes)} 网，" + "、".join(changes[:4]))
    if review["powerSpans"]:
        rows = (f"{s['net']} 层 ID {s['layer']} {s['lengthMm']:.2f} mm × {s['widthMil']:g} mil"
                for s in review["powerSpans"][:3])
        fields.append("电源等宽段复核 " + "、".join(rows) + "，按支路电流核对并联铜路和压降")
    return "；".join(fields)


def _direction(a, b):
    return tuple(0 if abs(d) < POSITION_TOL else (1 if d > 0 else -1) for d in (b[0] - a[0], b[1] - a[1]))


def _staircases(lines, excluded):
    groups = defaultdict(list)
    for line in lines:
        if line["net"] and line["net"] not in excluded:
            groups[line["net"], line["layer"], line["width"]].append(line)
    for (net, layer, width), group in groups.items():
        for points, chain in _chains(group):
            directions = [_direction(a, b) for a, b in pairwise(points)]
            i = 0
            while i + 6 < len(chain):
                axis = directions[i]
                diagonal = directions[i + 1]
                if sum(map(abs, axis)) != 1 or any(d == 0 or a not in (0, d) for a, d in zip(axis, diagonal)):
                    i += 1
                    continue
                j = i
                while j + 2 < len(chain) and directions[j + 1:j + 3] == [diagonal, axis]:
                    a, b = points[j + 1:j + 3]
                    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
                    if abs(dx - dy) > POSITION_TOL or max(dx, dy) > width + POSITION_TOL:
                        break
                    j += 2
                if j - i >= 6:
                    yield net, layer, points[i:j + 2], chain[i:j + 1]
                    i = j + 1
                else:
                    i += 1


def staircase_report(lines, excluded=()):
    """只报告单调、至少三个短 45° 台阶的线段串。一个正常倒角和往返等长线不在此列。"""
    return [{"net": net, "layer": layer, "startMil": pts[0], "endMil": pts[-1], "segments": len(chain)}
            for net, layer, pts, chain in _staircases(lines, excluded)]


def _transitions(start, end, axis, width):
    major = 0 if axis[0] else 1
    minor = 1 - major
    advance = abs(end[major] - start[major])
    offset = abs(end[minor] - start[minor])
    slack = advance - offset - 2 * width
    if slack < 0:
        return
    # 先尝试中间，再向两端移动；保留两端至少一倍线宽的直线出线。
    for k in sorted(range(25), key=lambda n: (abs(n - 12), n)):
        before = width + slack * k / 24
        first, last = list(start), list(end)
        first[major] += axis[major] * before
        last[major] = first[major] + axis[major] * offset
        yield [start, tuple(first), tuple(last), end]


def _contacts(points, width, other_lines, pads, vias):
    """保留同网的线、焊盘和过孔上的每个接点，含端点未拆分的 T 接。"""
    path = list(pairwise(points))
    radius = width / 2 + POSITION_TOL
    lines = {i for i, (a, b, w) in enumerate(other_lines)
             if any(seg_seg(a, b, c, d) <= radius + w / 2 for c, d in path)}
    pads_hit = {i for i, box in enumerate(pads) if any(seg_rect(a, b, box) <= radius for a, b in path)}
    vias_hit = {i for i, (p, diameter) in enumerate(vias) if any(_pt_seg(p, a, b) <= radius + diameter / 2 for a, b in path)}
    return lines, pads_hit, vias_hit


def plan_cleanup(routed, pads, board_mil, slots, excluded, fixed=(), origin=(0, 0)):
    """用真实铜线规划同一端点、线宽和走线长度的 45° 转接。坐标只在发给编辑器时平移回去。"""
    ox, oy = origin
    world = routed["lines"]
    lines = [{**l, "x0": l["x0"] - ox, "y0": l["y0"] - oy, "x1": l["x1"] - ox, "y1": l["y1"] - oy}
             for l in world]
    vias = [{**v, "x": v["x"] - ox, "y": v["y"] - oy} for v in routed["vias"]]
    arc_groups = {(a["net"], a["layer"]) for a in routed.get("arcs", [])}
    layer_data = {}
    edits = []
    working = {l["id"]: l for l in world}
    kept = verify_kept(fixed, world)
    for net, layer, path, chain in _staircases(lines, excluded):
        if (net, layer) in arc_groups:
            continue
        if layer not in layer_data:
            layer_pads = {ref: {"pads": [p for p in c["pads"] if p["layer"] == layer or p["tht"]]}
                          for ref, c in pads.items()}
            layer_lines = [l for l in lines if l["layer"] == layer]
            obstacles = Obstacles(layer_pads, board_mil, [], None, existing=layer_lines, existing_vias=vias, slots=slots)
            layer_data[layer] = layer_pads, layer_lines, obstacles
        layer_pads, layer_lines, obstacles = layer_data[layer]
        ids = {l["id"] for l in chain}
        width = chain[0]["width"]
        neighbors = [(*_ends(l), l["width"]) for l in layer_lines if l["net"] == net and l["id"] not in ids]
        terminals = [pad_box(p) for c in layer_pads.values() for p in c["pads"] if p["net"] == net]
        same_vias = [((v["x"], v["y"]), v["d"]) for v in vias if v["net"] == net]
        contacts = _contacts(path, width, neighbors, terminals, same_vias)
        start = min(_ends(chain[0]), key=lambda p: math.dist(p, path[0]))
        end = min(_ends(chain[-1]), key=lambda p: math.dist(p, path[-1]))
        for candidate in _transitions(start, end, _direction(path[0], path[1]), width):
            if obstacles.clear(net, candidate, width) is not None:
                continue
            if _contacts(candidate, width, neighbors, terminals, same_vias) != contacts:
                continue
            points = [(x + ox, y + oy) for x, y in candidate]
            new_lines = [{"net": net, "layer": layer, "width": width, "x0": a[0], "y0": a[1], "x1": b[0], "y1": b[1]}
                         for a, b in pairwise(points)]
            if verify_kept(fixed, [l for key, l in working.items() if key not in ids] + new_lines) != kept:
                continue
            edits.append({"ids": sorted(ids), "lines": new_lines})
            for key in ids:
                del working[key]
            working.update({(len(edits), i): l for i, l in enumerate(new_lines)})
            obstacles.add(net, candidate, width)
            break
    return edits
