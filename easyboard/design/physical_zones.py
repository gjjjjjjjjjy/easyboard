"""按实际端点核对局部铺铜、敏感区域及禁铺，坐标为编辑器绝对 mil。"""
from collections import defaultdict
import math

from .pcb_place import _pad_extent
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
        if win.get("purpose") not in ("noPour", "quiet"):
            errors.append(f"{label}.purpose 应为 noPour 或 quiet")
        if not isinstance(win.get("reason"), str) or not win["reason"].strip():
            errors.append(f"{label}.reason 需给出依据和用途")
    return errors


def inspect_zones(spec, pcb, pads, pending):
    fills = defaultdict(list)
    for item in pcb["fills"]:
        rings = parse_rings(item["polygon"])
        if rings:
            fills[item["layer"],item["net"]].append(rings)
        else:
            pending.append(f"{item['net']} 铜层 {item['layer']} 轮廓不可读")
    coverage = []
    for net, prop in spec.net_props.items():
        if "pourGroups" in prop:
            groups = prop["pourGroups"]
        elif "pourAnchors" in prop:
            groups = [prop["pourAnchors"]]
        elif prop.get("pour") is True:
            groups = [spec.nets[net]]
        else:
            continue
        for group in groups:
            if any(pin not in pads for pin in group):
                pending.append(f"{net} 局部铜皮锚点缺失 {group}")
                continue
            actual = {pads[pin]["net"] for pin in group}
            if len(actual) != 1 or not all(actual):
                pending.append(f"{net} 局部铜皮锚点网络不一致 {group}")
                continue
            name, = actual
            witnesses = {}
            for pin in group:
                point = pads[pin]["x"], pads[pin]["y"]
                witnesses[pin] = [i for i, rings in enumerate(fills[1,name])
                                  if _inside(point,rings[0]) and not any(_inside(point,h) for h in rings[1:])]
            common = set.intersection(*(set(v) for v in witnesses.values()))
            coverage.append(dict(net=net,actual=name,topPieces=witnesses,shared=sorted(common)))
            if not common:
                pending.append(f"{net} {group} 的焊盘中心未落在同一块顶层实铺铜内，复核热焊盘、孔洞、分支与铜颈")
    regions = pcb.get("regions", [])
    result = {"power":coverage, "windows":[], "regionCount":len(regions)}
    windows = spec.routing.get("reviewWindows", [])
    if not windows:
        return result
    from importlib.util import find_spec
    if find_spec("shapely") is None:
        pending.extend(f"{w['name']} 缺 CAM 几何库，逐层核对禁铺及走线" for w in windows)
        return result
    from shapely import union_all
    from shapely.geometry import box, Polygon, LineString, Point
    for w in windows:
        key = w["name"]
        if any(pin not in pads for pin in w["pins"]):
            pending.append(f"{key} 复核区缺实际焊盘 {w['pins']}")
            continue
        from .stackup import COPPER_LAYERS
        if tuple(pcb["copper"]) != COPPER_LAYERS[spec.copper_layers]:
            pending.append(f"{key} 实读叠层与规格不一致，先确定物理层序")
            continue
        layer = pcb["copper"][w["layer"]-1]
        rect = union_all([box(*_pad_extent(pads[p])) for p in w["pins"]]).envelope
        rect = rect.buffer(w["marginMm"]/.0254, join_style=2)
        row = dict(name=key,purpose=w["purpose"],reason=w["reason"],layer=layer,boundsMil=rect.bounds)
        result["windows"].append(row)
        if w["purpose"] == "quiet":
            reserved = {pads[p]["net"] for p in w["pins"]}
            row["tracks"] = sorted({l["net"] for l in pcb["lines"] if l["layer"]==layer and l["net"] not in reserved
                and rect.distance(LineString([(l["x0"],l["y0"]),(l["x1"],l["y1"])])) <= l["width"]/2})
            row["vias"] = sorted({v["net"] for v in pcb["vias"] if v["net"] not in reserved
                and rect.distance(Point(v["x"], v["y"])) <= v["d"]/2})
            if row["tracks"] or row["vias"] or pcb["arcNets"]:
                pending.append(f"{key} L{w['layer']} 复核穿越铜线 {row['tracks']}、过孔投影 {row['vias']}、全板弧线网 {pcb['arcNets']}")
            continue
        masks = []
        for region in regions:
            if region["layer"] != layer or 7 not in region["rules"] or region.get("name") == NOPOUR_NAME:
                continue
            path = region.get("path")
            if not path or "ARC" in path:
                pending.append(f"{key} 禁铺 {region['id']} 需实测轮廓")
                continue
            rings = parse_rings([path], scale=1)
            if len(rings) == 1 and Polygon(rings[0]).is_valid:
                masks.append(Polygon(rings[0]))
        row["maskCovered"] = bool(masks and union_all(masks).covers(rect))
        copper = []
        for (ly, net), pieces in fills.items():
            if ly != layer:
                continue
            for rings in pieces:
                shape = Polygon(rings[0],rings[1:])
                if shape.is_valid:
                    copper.append(shape.intersection(rect))
                else:
                    pending.append(f"{key} {net} 铜皮多边形无效，需 CAM 复测")
        row["pourMm2"] = round(union_all(copper).area*.0254**2,6)
        if not row["maskCovered"] or row["pourMm2"] > 0:
            pending.append(f"{key} L{w['layer']} 禁铺覆盖 {row['maskCovered']}，区内实铺 {row['pourMm2']} mm²，核对规则和 Gerber")
    return result
