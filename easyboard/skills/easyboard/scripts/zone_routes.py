"""Read-only foreign-trace and through-via inspection inside a PCB polygon.

Read pcb_pads.js output with signalIntegrity=true. Board dimensions in this
dump are mil. Input polygon and reported coordinates are board millimetres.
This checks traces and through vias. It does not check pours, pads or net ties.
"""
import argparse
import json
from math import isfinite
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon

MIL_MM = 0.0254


def inspect(data, polygon, layer, allowed):
    if layer not in data["copper"]:
        raise ValueError(f"回读中没有所选铜层 {layer}")
    if polygon.is_empty or not polygon.is_valid or polygon.area == 0:
        raise ValueError("保护区需要有效且有面积的毫米坐标多边形")
    hits = []
    for t in data["lines"]:
        if t["layer"] != layer or t["net"] in allowed:
            continue
        a = (t["x0"] * MIL_MM, t["y0"] * MIL_MM)
        b = (t["x1"] * MIL_MM, t["y1"] * MIL_MM)
        w = t["width"] * MIL_MM
        if not all(isfinite(v) for v in (*a, *b, w)) or w <= 0:
            raise ValueError(f"无效走线几何：{t}")
        trace = Point(a) if a == b else LineString((a, b))
        if polygon.distance(trace) <= w / 2:
            hits.append({"kind": "track", "net": t["net"], "fromMm": a, "toMm": b, "widthMm": w})
    for v in data["vias"]:
        if v["net"] in allowed:
            continue
        if v["type"] != 0:
            raise ValueError("该回读未提供盲埋孔的起止层，请用完整 CAM 工程复核")
        x, y, d = (v[k] * MIL_MM for k in ("x", "y", "d"))
        if not all(isfinite(n) for n in (x, y, d)) or d <= 0:
            raise ValueError(f"无效过孔几何：{v}")
        if polygon.distance(Point(x, y)) <= d / 2:
            hits.append({"kind": "via", "net": v["net"], "xyMm": [x, y], "diameterMm": d})
    arcs = set(data["arcNets"]) - set(allowed)
    if "arcs" in data:
        arcs = {a["net"] for a in data["arcs"] if a["layer"] == layer and a["net"] not in allowed}
    return {"layer": layer, "allowed": sorted(allowed), "polygonMm": list(polygon.exterior.coords)[:-1],
            "hits": hits, "arcNetsRequiringCAM": sorted(arcs, key=str), "ok": not hits and not arcs}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("readback", type=Path)
    p.add_argument("--layer", type=int, help="只核对这一层的编辑器 ID。省略时核对全部启用铜层。")
    p.add_argument("--point", nargs=2, type=float, action="append", required=True, metavar=("X_MM","Y_MM"))
    p.add_argument("--allow", action="append", default=[], metavar="NET")
    a = p.parse_args()
    doc = json.loads(a.readback.read_text(encoding="utf-8"))
    data = doc["output"] if "output" in doc else doc
    if a.layer is None:
        layers = data["copper"]
        if not layers:
            p.error("回读中没有启用铜层")
        results = [inspect(data, Polygon(a.point), layer, a.allow) for layer in layers]
        report = {"layers": results, "ok": all(item["ok"] for item in results)}
    else:
        report = inspect(data, Polygon(a.point), a.layer, a.allow)
    report["readback"] = str(a.readback)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
