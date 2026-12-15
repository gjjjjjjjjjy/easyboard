"""按实际端点核对局部铺铜、敏感区域及禁铺，坐标为编辑器绝对 mil。"""
from collections import Counter, defaultdict
import math

from .pcb_place import _pad_extent
from .pours import pad_face
from .stackup import COPPER_LAYERS
from .spec import DesignSpec
from .stitching import parse_rings, _inside, NOPOUR_NAME


def validate_windows(windows, seen, layers):
    if not isinstance(windows, list):
        return ["pcb.routing.reviewWindows 需要数组"]
    errors, names = [], set()
    for i, win in enumerate(windows):
        label = f"pcb.routing.reviewWindows[{i}]"
        if not isinstance(win, dict):
            errors.append(f"{label} 需要对象")
            continue
        key = win.get("name")
        if not isinstance(key, str) or not key.strip() or key in names:
            errors.append(f"{label} 需要唯一名称")
        else:
            names.add(key)
        anchors = win.get("pins")
        if not isinstance(anchors, list) or not anchors or any(not isinstance(p,str) or p not in seen for p in anchors):
            errors.append(f"{label}.pins 需要已接网的锚点")
        margin = win.get("marginMm")
        if type(margin) not in (int,float) or not math.isfinite(margin) or margin < 0:
            errors.append(f"{label}.marginMm 需要非负有限数值")
        if type(win.get("layer")) is not int or not 1 <= win["layer"] <= layers:
            errors.append(f"{label}.layer 按顶到底填写 1 到 {layers}")
        if "write" in win:
            if type(win["write"]) is not bool:
                errors.append(f"{label}.write 应为布尔值")
            if win["write"] is True and (win.get("purpose") != "noPour" or win.get("layer") not in (1, layers)):
                errors.append(f"{label}.write 只允许在顶层或底层实画 noPour，保留内层参考面")
        if win.get("purpose") not in ("noPour", "quiet"):
            errors.append(f"{label}.purpose 应为 noPour 或 quiet")
        if not isinstance(win.get("reason"), str) or not win["reason"].strip():
            errors.append(f"{label}.reason 需给出依据和用途")
    return errors


def pour_paths(paths):
    """原生覆铜的轮廓和热焊盘辐条。路径及线宽以 10 mil 为单位，量测圆弧弓高上限 0.01 mil。"""
    result = []
    for path in paths:
        if len(path) < 5:
            raise ValueError("覆铜路径缺坐标")
        x, y = path[0]*10, path[1]*10
        points = [(x, y)]
        i = 2
        while i < len(path):
            if path[i] == "ARC":
                angle, tx, ty = path[i+1:i+4]
                if not 0 < abs(angle) < 360:
                    raise ValueError(f"覆铜圆弧角度异常 {angle}")
                sweep = math.radians(angle)
                tx, ty = tx*10, ty*10
                k = .5 / math.tan(sweep/2)
                cx, cy = (x+tx)/2 - (ty-y)*k, (y+ty)/2 + (tx-x)*k
                radius = math.hypot(x-cx, y-cy)
                start = math.atan2(y-cy, x-cx)
                if radius == 0:
                    raise ValueError("覆铜圆弧端点重合")
                step = 2*math.acos(1-min(1, .01/radius))
                count = max(2, math.ceil(abs(sweep)/step))
                for j in range(1, count):
                    a = start + sweep*j/count
                    points.append((cx + radius*math.cos(a), cy + radius*math.sin(a)))
                x, y = tx, ty
                i += 4
            else:
                if path[i] == "L":
                    i += 1
                if isinstance(path[i], str):
                    raise ValueError(f"覆铜路径命令需核对 {path[i]}")
                x, y = path[i]*10, path[i+1]*10
                i += 2
            points.append((x, y))
        result.append(points)
    return result


def spoke_contacts(point, strokes, pieces):
    """同层同网，一条辐条必须覆盖盘心并与实铺片有正面积交集。"""
    from shapely.geometry import LineString, Point, Polygon
    center = Point(point)
    contacts = []
    for line, width in strokes:
        path = LineString(line)
        if path.distance(center) < width/2:
            contacts.append(path.buffer(width/2, quad_segs=32))
    hits = []
    if contacts:
        for i, rings in enumerate(pieces):
            shape = Polygon(rings[0],rings[1:])
            if shape.is_valid and any(shape.intersection(c).area > 0 for c in contacts):
                hits.append(i)
    return hits


def _contacts(name, group, pads, fills, strokes, stack, cam, pending):
    """同片只在同一物理层比较。贯通盘可在任一实铺层接入。"""
    faces = {pin: pad_face(pads[pin]) for pin in group}
    layers = {}
    shared = []
    for layer in stack:
        pieces = fills.get((layer, name), ())
        relief = [(line, width) for n, line, width in strokes[layer] if n == name]
        if relief and not cam:
            pending.append(f"{name} 铜层 ID {layer} 需 CAM 几何库实测热焊盘辐条")
        direct, thermal = {}, {}
        for pin in group:
            direct[pin], thermal[pin] = [], []
            if faces[pin] not in (layer, 12):
                continue
            point = pads[pin]["x"], pads[pin]["y"]
            direct[pin] = [i for i, rings in enumerate(pieces)
                           if _inside(point, rings[0]) and not any(_inside(point, h) for h in rings[1:])]
            if relief and cam:
                thermal[pin] = spoke_contacts(point, relief, pieces)
        common = set.intersection(*(set(direct[p] + thermal[p]) for p in group))
        layers[layer] = dict(direct=direct, thermal=thermal, shared=sorted(common))
        if common:
            shared.append(layer)
    return layers, shared


def _power_coverage(spec, pads, fills, strokes, pending, cam):
    from .netclass import net_kind, POUR_CURRENT_MA
    coverage = []
    requested = 0
    for net, prop in spec.net_props.items():
        mode = "explicit"
        if "pourGroups" in prop:
            groups = prop["pourGroups"]
        elif "pourAnchors" in prop:
            groups = [prop["pourAnchors"]]
        elif prop.get("pour") is True:
            groups = [spec.nets[net]]
        elif (net_kind(net, spec.net_props) == "power" and prop.get("pour") is not False
              and float(prop.get("currentMa", 0)) >= POUR_CURRENT_MA and spec.power.get("pour") != "off"):
            groups = [spec.nets[net]]
            mode = "auto"
        else:
            continue
        stack = COPPER_LAYERS[spec.copper_layers]
        requested += len(groups)
        for group in groups:
            if any(pin not in pads for pin in group):
                pending.append(f"{net} 局部铜皮锚点缺失 {group}")
                continue
            actual = {pads[pin]["net"] for pin in group}
            if len(actual) != 1 or not all(actual):
                pending.append(f"{net} 局部铜皮锚点网络不一致 {group}")
                continue
            name, = actual
            layers, shared = _contacts(name, group, pads, fills, strokes, stack, cam, pending)
            # 旧版 topPieces / thermalPieces 只描述顶层。跨层结果保留真实的层号和片号。
            row = dict(net=net, actual=name, mode=mode, topPieces=layers[1]["direct"],
                       thermalPieces=layers[1]["thermal"], byLayer={l: v for l, v in layers.items() if (l, name) in fills},
                       sharedLayers=shared,
                       shared=layers[shared[0]]["shared"] if shared else [])
            coverage.append(row)
            if not shared:
                outside = [pin for pin in group if not any(x["direct"][pin] or x["thermal"][pin]
                                                           for x in layers.values())]
                row["outside"] = outside
                label = "自动电源区" if mode == "auto" else "指定电源区"
                pins = outside if outside else group
                pending.append(f"{net} {label}未证实同片 · {len(pins)} 个端点 {pins[:5]}，核对支路铜颈、跨层过孔或走线承载与压降")
    return coverage, requested



def inspect_zones(spec, pcb, pads, pending, *, power_nets=()):
    fills = defaultdict(list)
    unreadable = defaultdict(list)
    strokes = defaultdict(list)
    for index, item in enumerate(pcb["fills"]):
        try:
            rings = pour_paths(item["polygon"])
        except (ValueError, IndexError, TypeError) as exc:
            pending.append(f"覆铜路径 fills[{index}] 量测失败 {exc}")
            unreadable[item["net"], item["layer"]].append(index)
            continue
        if item.get("fill") is False:
            width = item.get("lineWidth")
            if rings and type(width) in (int,float) and width > 0:
                strokes[item["layer"]].extend((item["net"], line, width*10) for line in rings)
            else:
                unreadable[item["net"], item["layer"]].append(index)
        elif rings and all(len(ring) >= 3 for ring in rings):
            fills[item["layer"],item["net"]].append(rings)
        else:
            unreadable[item["net"], item["layer"]].append(index)
    for (net, layer), indices in unreadable.items():
        pending.append(f"{net} 铜层 {layer} 轮廓不可读 ×{len(indices)}，见 zones.unreadableFills 对应的 fills 下标")
    from importlib.util import find_spec
    cam = find_spec("shapely") is not None
    coverage, requested_groups = _power_coverage(spec, pads, fills, strokes, pending, cam)
    regions = pcb.get("regions", [])
    # 读回按 PCB 网名统计，保留自动规划和手工绘制的铜皮。整板地与去孤岛区域单列。
    observed = {}
    for net in power_nets:
        ends = spec.nets[net]
        names = {pads[p]["net"] for p in ends if p in pads}
        if len(names) == 1 and all(names) and all(p in pads for p in ends):
            name, = names
            observed[net] = dict(actual=name, layers=sorted(ly for ly, n in fills if n == name),
                                 unreadable=sum(len(ids) for (n, ly), ids in unreadable.items() if n == name))
    # 原板可能有比规格更细的电源分区。变化留给设计评审，走线替代时也能说明原因。
    previous = Counter((p["net"], p["layer"]) for p in pcb.get("previousPours", []))
    current = Counter((p["net"], p["layer"]) for p in pcb.get("nativeNetworks", {}).get("pours", []))

    for net, row in observed.items():
        actual = row["actual"]
        original = {layer for name, layer in previous if name == actual}
        lost = sorted(original.difference(row["layers"]))
        if lost:
            row["removedLayers"] = lost
            pending.append(f"{net} 原板铜层 ID {lost} 的分区未读到实铜，核对替代路径、过孔和载流")
        reduced = sorted(layer for layer in original.intersection(row["layers"])
                         if 0 < current[actual, layer] < previous[actual, layer])
        if reduced:
            row["reducedLayers"] = reduced
            pending.append(f"{net} 铜层 ID {reduced} 的区域数减少，核对合并后的支路端点与铜颈")
    result = {"power":coverage, "windows":[], "regionCount":len(regions),
              "requestedGroups":requested_groups, "unmappedPower":sorted(set(power_nets) - observed.keys()),
              "observedPower":observed, "requestedWindows":len(spec.routing.get("reviewWindows", [])),
              "noPourCount":sum(7 in r["rules"] and r.get("name") != NOPOUR_NAME for r in regions)}
    if isinstance(spec, DesignSpec):
        from .netclass import reference_ground
        main = reference_ground(spec)
        if main:
            ends = spec.nets[main]
            names = {pads[p]["net"] for p in ends if p in pads}
            if len(names) == 1 and all(names) and all(p in pads for p in ends):
                name, = names
                order = COPPER_LAYERS[spec.copper_layers]
                result["ground"] = dict(net=main, actual=name, layers=[
                    {"physical": i, "id": ly, "pieces": len(fills.get((ly,name), ())),
                     "unreadable": len(unreadable.get((name,ly), ()))}
                    for i, ly in enumerate(order, 1)])
            else:
                result["ground"] = {"net":main, "layers":[]}
    if result.get("ground", {}).get("layers") and spec.copper_layers >= 4:
        missing = [row["physical"] for row in result["ground"]["layers"]
                   if row["id"] in (1, 2) and not row["pieces"]]
        if missing:
            pending.append(f"外层 L{missing} 未读到主地实铺，核对同层净空范围和回流方案")
        if power_nets and not any(row["layers"] for row in observed.values()):
            pending.append("多层板未读到电源实铺。核对入口、变换器与支路的 pourGroups，走线供电需核承载及压降")
    windows = spec.routing.get("reviewWindows", [])
    if unreadable:
        result["unreadableFills"] = [
            {"net": net, "layer": layer, "indices": indices}
            for (net, layer), indices in unreadable.items()
        ]
    if not windows:
        return result
    # getAllLayers 的 ID 枚举与叠层顺序是两回事。用本层数的编号表映射，缺层、重号均须暴露。
    stack = COPPER_LAYERS[spec.copper_layers]
    if sorted(pcb["copper"]) != sorted(stack):
        pending.append(f"铜层 ID {pcb['copper']} 与 {list(stack)} 不符，{len(windows)} 个复核区未测")
        return result
    if not cam:
        pending.extend(f"{w['name']} 缺 CAM 几何库，逐层核对禁铺及走线" for w in windows)
        return result
    from shapely import union_all
    from shapely.geometry import box, Polygon, LineString, Point
    for w in windows:
        key = w["name"]
        if any(pin not in pads for pin in w["pins"]):
            pending.append(f"{key} 复核区缺实际焊盘 {w['pins']}")
            continue
        layer = stack[w["layer"]-1]
        rect = union_all([box(*_pad_extent(pads[p])) for p in w["pins"]]).envelope
        rect = rect.buffer(w["marginMm"]/.0254, join_style=2)
        row = dict(name=key,purpose=w["purpose"],reason=w["reason"],layer=layer,
                   physicalLayer=w["layer"],boundsMil=rect.bounds)
        result["windows"].append(row)
        if w["purpose"] == "quiet":
            reserved = {pads[p]["net"] for p in w["pins"]}
            row["tracks"] = sorted({l["net"] for l in pcb["lines"] if l["layer"]==layer and l["net"] not in reserved
                and rect.distance(LineString([(l["x0"],l["y0"]),(l["x1"],l["y1"])])) <= l["width"]/2})
            row["vias"] = sorted({v["net"] for v in pcb["vias"] if v["net"] not in reserved
                and rect.distance(Point(v["x"], v["y"])) <= v["d"]/2})
            row["needsReview"] = bool(row["tracks"] or row["vias"] or pcb["arcNets"])
            if row["needsReview"]:
                pending.append(f"{key} L{w['layer']} 复核穿越铜线 {row['tracks']}、过孔投影 {row['vias']}、全板弧线网 {pcb['arcNets']}")
            continue
        masks = []
        uncertain_mask = False
        for region in regions:
            if region["layer"] != layer or 7 not in region["rules"] or region.get("name") == NOPOUR_NAME:
                continue
            path = region.get("path")
            if path and isinstance(path[0], list) and len(path) == 1:
                path = path[0]
            if not path or "ARC" in path:
                uncertain_mask = True
                pending.append(f"{key} 禁铺 {region['id']} 需实测轮廓")
                continue
            rings = parse_rings([path], scale=1)
            if len(rings) == 1 and Polygon(rings[0]).is_valid:
                masks.append(Polygon(rings[0]))
            else:
                uncertain_mask = True
                pending.append(f"{key} 禁铺 {region['id']} 轮廓无效")
        row["maskCovered"] = bool(masks and union_all(masks).covers(rect))
        copper = []
        for _, points, width in strokes[layer]:
            line = LineString(points)
            if line.distance(rect) <= width/2:
                copper.append(line.buffer(width/2, quad_segs=32).intersection(rect))
        uncertain_fill = any(ly == layer for _, ly in unreadable)
        for (ly, net), pieces in fills.items():
            if ly != layer:
                continue
            for rings in pieces:
                shape = Polygon(rings[0],rings[1:])
                if shape.envelope.disjoint(rect):
                    continue
                if shape.is_valid:
                    copper.append(shape.intersection(rect))
                else:
                    uncertain_fill = True
                    pending.append(f"{key} {net} 铜皮多边形无效，需 CAM 复测")
        area = union_all(copper).area*.0254**2
        row["pourMm2"] = None if uncertain_fill else area
        row["needsReview"] = uncertain_mask or uncertain_fill or not row["maskCovered"] or area > 0
        if uncertain_fill:
            pending.append(f"{key} L{w['layer']} 实铺轮廓不完整，禁铺覆盖 {row['maskCovered']}，从 Gerber 复测")
        elif row["needsReview"]:
            pending.append(f"{key} L{w['layer']} 禁铺覆盖 {row['maskCovered']}，区内实铺 {row['pourMm2']} mm²，核对规则和 Gerber")
    return result


def zone_summary(zones):
    """展示读回事实。局部热铜、整网覆铜和同组焊盘实铺各有不同的证明范围。"""
    observed = zones["observedPower"]
    nets = [n for n, row in observed.items() if row["layers"]]
    groups = zones["power"]
    text = [f"电源实铺 {len(nets)}/{len(observed)} 网"]
    if "ground" in zones:
        rows = zones["ground"]["layers"]
        labels = []
        for row in rows:
            if row["pieces"]:
                state = "有"
            elif row["unreadable"]:
                state = "待核"
            else:
                state = "未读到"
            if row["physical"] in (1, len(rows)):
                labels.append(("顶" if row["physical"] == 1 else "底") + state)
            elif row["pieces"]:
                labels.append(f"L{row['physical']}有")
        text.insert(0, "地铜 " + ("、".join(labels) if rows else "网络待对应"))
    if nets:
        text.append("、".join(nets[:5]))
    if zones["unmappedPower"]:
        text.append(f"另有 {len(zones['unmappedPower'])} 网待对应")
    if any(row["unreadable"] for row in observed.values()):
        text.append("有轮廓待核")
    if zones["requestedGroups"]:
        text.append(f"同层同片 {sum(bool(g['shared']) for g in groups)}/{zones['requestedGroups']} 组")
    else:
        text.append("未指定分组")
    changed = [net for net, row in observed.items() if row.get("removedLayers") or row.get("reducedLayers")]
    if changed:
        text.append("原分区变化 " + "、".join(changed[:5]))
    text.append(f"禁铺 {zones['noPourCount']} 区（去孤岛除外）")
    if zones["requestedWindows"]:
        done = len(zones["windows"])
        pending = zones["requestedWindows"] - done + sum(w["needsReview"] for w in zones["windows"])
        text.append(f"窗口已量 {done}/{zones['requestedWindows']}，待核 {pending}")
    return " · ".join(text)


def routed_keepouts(pairs, windows, routed, pads, outline, layers):
    """按实际走线建立外层差分禁铺区。只写显式选择实画的测量窗口。"""
    from .differential import COPLANAR_CLEAR

    marked = [w for w in windows if w.get("write") is True]
    if not pairs and not marked:
        return []
    from shapely import union_all
    from shapely.geometry import box, LineString, Point

    board = box(*outline)
    masks = []
    for pair in pairs:
        nets = {pair["positive"], pair["negative"]}
        if any(arc["net"] in nets for arc in routed["arcs"]):
            raise ValueError(f"{pair['name']} 有差分圆弧，需要按原生路径建立净空")
        for layer in (1, 2):
            # 八边形端帽内切半径覆盖要求的净空，另留读写量化余量。
            pieces = []
            for line in routed["lines"]:
                if line["net"] in nets and line["layer"] == layer:
                    shape = LineString([(line["x0"], line["y0"]), (line["x1"], line["y1"])])
                    radius = (line["width"]/2 + COPLANAR_CLEAR + .2) / math.cos(math.pi/8)
                    pieces.append(shape.buffer(radius, quad_segs=2))
            if not pieces:
                continue
            for via in routed["vias"]:
                if via["net"] in nets:
                    radius = (via["d"]/2 + COPLANAR_CLEAR + .2) / math.cos(math.pi/8)
                    pieces.append(Point(via["x"], via["y"]).buffer(radius, quad_segs=2))
            shape = union_all(pieces, grid_size=.01).intersection(board)
            for part in shape.geoms if shape.geom_type == "MultiPolygon" else [shape]:
                if part.is_empty or part.geom_type != "Polygon" or part.interiors:
                    raise ValueError(f"{pair['name']} L{layer} 差分禁铺需要核对分支与闭合回路")
                masks.append(dict(layer=layer, name="EasyBoard 差分 " + pair["name"],
                                  points=list(part.exterior.coords)[:-1]))
    if marked:
        terminals = {f"{ref}.{q['num']}": q for ref, part in pads.items() for q in part["pads"]}
        for win in marked:
            ly = layers[win["layer"] - 1]
            # 比测量框略宽，避免原生区域量化在边界留下细缝。
            bounds = union_all([box(*_pad_extent(terminals[p])) for p in win["pins"]]).envelope
            shape = bounds.buffer(win["marginMm"]/.0254 + .2, join_style=2)
            if not board.covers(shape):
                raise ValueError(f"{win['name']} 禁铺框超出板框，核对锚点和外扩量")
            masks.append(dict(layer=ly, name="EasyBoard 局部 " + win["name"],
                              points=list(shape.exterior.coords)[:-1]))
    return masks
