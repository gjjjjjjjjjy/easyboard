"""本体、封装丝印与焊盘装配间距。封装局部 mil → 同面器件的实际投影。"""
from __future__ import annotations
import math
from itertools import combinations


def extremes(path):
    """保留圆弧经过的坐标极值，扫角单位为度。"""
    if path[0] == "R":
        _, x, y, w, h, angle, radius = path
        if angle != 0:
            raise ValueError("封装内旋转矩形需核对外形方向")
        yield x, y-h
        yield x+w, y
        return
    if path[0] == "CIRCLE":
        _, x, y, radius = path
        yield x-radius, y-radius
        yield x+radius, y+radius
        return
    x, y = path[:2]
    yield x, y
    i = 2
    while i < len(path):
        if path[i] == "L":
            i += 1
        if path[i] == "ARC":
            angle, tx, ty = path[i+1:i+4]
            sweep = math.radians(angle)
            if not 0 < abs(angle) < 360:
                raise ValueError(f"元件外形圆弧角度异常 {angle}")
            k = 0.5 / math.tan(sweep/2)
            cx = (x+tx)/2 - (ty-y)*k
            cy = (y+ty)/2 + (tx-x)*k
            radius = math.hypot(x-cx, y-cy)
            start = math.atan2(y-cy, x-cx)
            for a in (0, math.pi/2, math.pi, 1.5*math.pi):
                travel = (a-start) if sweep > 0 else (start-a)
                if travel % math.tau <= abs(sweep):
                    yield cx + radius*math.cos(a), cy + radius*math.sin(a)
            x, y = tx, ty
            i += 4
        else:
            x, y = path[i:i+2]
            if isinstance(x, str):
                raise ValueError(f"元件外形含未识别路径 {x}")
            i += 2
        yield x, y


def body_boxes(data):
    boxes = {}
    for uid, fp in data["footprints"].items():
        pts = []
        outlines = []
        frame = {}
        ink = []
        for stroke in fp["silk"]:
            path = stroke["path"]
            rings = path if isinstance(path[0], list) else [path]
            half = stroke["width"]/2
            for ring in rings:
                for x,y in extremes(ring):
                    ink.extend([(x-half, y-half), (x+half, y+half)])
        if ink:
            xs, ys = zip(*ink)
            frame["ink"] = [min(xs), min(ys), max(xs), max(ys)]
        for shape in fp["shapes"]:
            rings = shape if isinstance(shape[0], list) else [shape]
            for ring in rings:
                pts.extend(extremes(ring))
                if len(ring) >= 6 and ring[0] != "R" and "ARC" not in ring and "CIRCLE" not in ring:
                    outlines.append(list(extremes(ring)))
        if pts:
            xs, ys = zip(*pts)
            frame["bounds"] = [min(xs), min(ys), max(xs), max(ys)]
            if len(outlines) == 1 and len(outlines[0]) == len(pts):
                frame["outline"] = outlines[0]
        boxes[uid] = frame
    return {ref: {**boxes[uid], "layer": data["layers"][ref]} for ref,uid in data["comps"].items()
            if uid in boxes}


def project(shape, angle, direction, x, y, points):
    if shape["layer"] not in (1, 2):
        raise ValueError("装配面必须是顶层或底层")
    rotation = math.radians(angle if direction == "ccw" else -angle)
    co, si = math.cos(rotation), math.sin(rotation)
    mirror = -1 if shape["layer"] == 2 else 1
    return [(x + a*mirror*co - b*si, y + a*mirror*si + b*co) for a,b in points]


def transform(shape, angle, direction, x=0, y=0, field="bounds"):
    left, bottom, right, top = shape[field]
    corners = project(shape, angle, direction, x, y,
                      [(a,b) for a in (left,right) for b in (bottom,top)])
    xs, ys = zip(*corners)
    return min(xs), min(ys), max(xs), max(ys)


def envelope(pad_box, shape, angle, direction, x=0, y=0):
    """封装占用框。候选放置时另按 PART_GAP 两侧各扩一半。"""
    boxes = [pad_box]
    for field in ("bounds", "ink"):
        if field in shape:
            boxes.append(transform(shape, angle, direction, x, y, field))
    return tuple(f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max)))


def conflict_groups(contacts):
    """将 A–B、B–C 等连锁冲突归到同一组。"""
    neighbors = {}
    for row in contacts:
        a,b = row["a"],row["b"]
        neighbors.setdefault(a,set()).add(b)
        neighbors.setdefault(b,set()).add(a)
    groups = []
    unseen = set(neighbors)
    while unseen:
        todo = {min(unseen)}
        members = set()
        while todo:
            ref = todo.pop()
            members.add(ref)
            todo.update(neighbors[ref] - members)
        unseen.difference_update(members)
        pairs = [r for r in contacts if r["a"] in members]
        worst = max(pairs,key=lambda row:row["deficitMm"])
        groups.append(dict(refs=sorted(members), count=len(pairs), worst=worst))
    return sorted(groups,key=lambda g:(-g["count"], -g["worst"]["deficitMm"]))


def evaluate(pads, shapes, direction):
    """外形外接框相交是待核的装配风险，不能推断异形件内部是否有空腔。"""
    if direction not in ("ccw", "cw"):
        raise ValueError("需实测封装旋转方向")
    boxes = {r: transform(shapes[r], c["rotation"], direction, c["x"], c["y"])
             for r,c in pads.items() if r in shapes and "bounds" in shapes[r]}
    overlaps = []
    from importlib.util import find_spec
    polygons = {}
    if find_spec("shapely") is not None:
        from shapely.geometry import Polygon
        for r in boxes:
            shape, part = shapes[r], pads[r]
            if "outline" in shape:
                poly = Polygon(project(shape, part["rotation"], direction, part["x"], part["y"], shape["outline"]))
                if poly.is_valid and poly.area > 0:
                    polygons[r] = poly
    for a,b in combinations(sorted(boxes), 2):
        if shapes[a]["layer"] != shapes[b]["layer"]:
            continue
        p, q = boxes[a], boxes[b]
        x0, y0 = max(p[0],q[0]), max(p[1],q[1])
        dx = min(p[2],q[2]) - x0
        dy = min(p[3],q[3]) - y0
        if dx > 1e-6 and dy > 1e-6:
            geometry = "外接框"
            if a in polygons and b in polygons:
                intersection = polygons[a].intersection(polygons[b])
                if intersection.area <= 1e-6:
                    continue
                x0, y0, x1, y1 = intersection.bounds
                dx, dy, geometry = x1-x0, y1-y0, "多边形"
            overlaps.append(dict(a=a,b=b,geometry=geometry,layer=shapes[a]["layer"], xMm=round(x0*.0254,3), yMm=round(y0*.0254,3),
                                 overlapXmm=round(dx*.0254,3), overlapYmm=round(dy*.0254,3)))
    from .pcb_place import _pad_extent, COURTYARD
    from .clearance import PART_GAP
    frames = {}
    for r, c in pads.items():
        if r not in shapes or not c["pads"]:
            continue
        lands = [_pad_extent(p) for p in c["pads"]]
        outer = tuple(f(b[i] for b in lands) + s * COURTYARD
                      for i,(f,s) in enumerate(((min,-1),(min,-1),(max,1),(max,1))))
        rect = envelope(outer, shapes[r], c["rotation"], direction, c["x"], c["y"])
        frames[r] = [v + s * PART_GAP/2 for v,s in zip(rect,(-1,-1,1,1))]
    contacts = []
    for a,b in combinations(sorted(frames),2):
        if shapes[a]["layer"] != shapes[b]["layer"]:
            continue
        p,q = frames[a], frames[b]
        dx = min(p[2]-q[0],q[2]-p[0])
        dy = min(p[3]-q[1],q[3]-p[1])
        if min(dx,dy) > 0.1:   # 编辑器坐标分辨率 0.1 mil
            contacts.append(dict(a=a, b=b, axis="x" if dx <= dy else "y", deficitMm=round(min(dx, dy)*.0254, 4)))
    return dict(envelopesMil=frames, clearance=contacts, groups=conflict_groups(contacts),
                missingSilk=sorted(r for r in pads if "ink" not in shapes.get(r,{})),
                boxesMil=boxes, envelopeOnly=sorted(set(boxes)-set(polygons)), missing=sorted(set(pads)-set(boxes)), overlaps=overlaps)


def messages(result):
    for o in result["overlaps"]:
        yield (f"{o['a']}–{o['b']} 第 48 层外形{o['geometry']}相交 {o['overlapXmm']} × {o['overlapYmm']} mm"
               f"（{o['xMm']}, {o['yMm']} mm）")
    for item in result["clearance"]:
        yield f"{item['a']}–{item['b']} 丝印/本体/焊盘装配框净距不足，沿最近轴还差 {item['deficitMm']} mm"
    if result["missingSilk"]:
        yield "缺封装丝印轮廓 " + "、".join(result["missingSilk"])
    if result["missing"]:
        yield "缺元件外形，需按封装图量实物边界 " + "、".join(result["missing"])



def saved_bodies(source, footprints, pcb_uuid):
    """从保存的原板读内嵌的封装原图，按 PCB 与封装 UUID 匹配。"""
    import json
    from pathlib import Path
    from .spec import SpecError

    data = {"footprints":{}, "comps":{}, "layers":{}}
    for ref,fp in footprints.items():
        if not isinstance(fp.get("footprint"),dict) or "uuid" not in fp["footprint"] or "layer" not in fp:
            raise SpecError([f"{ref} 缺封装 UUID 或安装面，请使用同板 pcb_prepare 记录"])
        data["comps"][ref] = fp["footprint"]["uuid"]
        data["layers"][ref] = fp["layer"]
    needed = set(data["comps"].values())
    board_ids = []
    current = None
    with Path(source).open(encoding="utf-8") as doc:
        for line in doc:
            if not line.startswith('{"type":'):
                continue
            header, payload = line.rstrip().split("||",1)
            kind = json.loads(header)["type"]
            if kind == "DOCHEAD":
                meta = json.loads(payload.removesuffix("|"))
                current = None
                if meta["docType"] == "PCB":
                    board_ids.append(meta["uuid"])
                if meta["docType"] == "FOOTPRINT" and meta["uuid"] in needed:
                    uid = meta["uuid"]
                    if uid in data["footprints"]:
                        raise SpecError([f"工程内有重复的封装文档 {uid}，请确认版本"])
                    current = {"shapes":[], "silk":[]}
                    data["footprints"][uid] = current
            elif current is not None and kind in ("FILL","POLY") and payload != "|":
                obj = json.loads(payload.removesuffix("|"))
                if obj["layerId"] == 48:
                    current["shapes"].append(obj["path"])
                if obj["layerId"] == 3:
                    current["silk"].append(dict(path=obj["path"],width=obj["width"] if kind=="POLY" else 0))
    if board_ids != [pcb_uuid]:
        raise SpecError([f"所选文件的 PCB {board_ids} 与封装记录 {pcb_uuid} 不一致"])
    missing = sorted(r for r,uid in data["comps"].items() if uid not in data["footprints"])
    if missing:
        raise SpecError([f"当前原板缺少对应封装文档 {missing}，请核实料号和运行目录"])
    return body_boxes(data)
