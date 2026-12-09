"""检测并合并编辑器补线产生的重复短台阶。走线和过孔坐标单位为 mil。"""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import pairwise

from .direct_route import Obstacles, _pt_seg, pad_box, seg_rect, seg_seg, verify_kept

POSITION_TOL = 0.01  # 编辑器内部坐标与 API 读回的舍入误差


def _ends(line):
    return (line["x0"], line["y0"]), (line["x1"], line["y1"])


def _node(point):
    return tuple(round(v, 3) for v in point)


def _chains(lines):
    """按端点串起同层同宽走线。在分支和端头断开。"""
    edges = [tuple(map(_node, _ends(line))) for line in lines]
    links = defaultdict(list)
    for index, (a, b) in enumerate(edges):
        links[a].append(index)
        links[b].append(index)
    seen = set()
    for start, adjacent in links.items():
        if len(adjacent) == 2:
            continue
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
                yield points, run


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
