"""List physical review targets, never infer a pass from candidate geometry."""
import argparse
from itertools import combinations
import json
import math
import re
import zipfile
from pathlib import Path


def strokes(text):
    """Proper crossings of horizontal/vertical strokes in Pro's mm absolute export."""
    fmt = re.search(r"%FSLAX\d(\d)Y\d\1\*%", text)
    if fmt is None or "%MOMM*%" not in text:
        raise ValueError("需嘉立创 Pro 毫米绝对坐标、前零省略的丝印文件")
    scale = 10 ** int(fmt[1])
    horizontal, vertical = [], []
    pos = None
    drawing = False
    for row in text.splitlines():
        if row == "G04 PolygonModel Start*":
            drawing = True
        if not drawing:
            continue
        match = re.fullmatch(r"G01X(-?\d+)Y(-?\d+)D0([12])\*", row)
        if match is None:
            pos = None
            continue
        x, y, op = map(int, match.groups())
        if pos is not None and op == 1:
            a, b = pos
            if x == a:
                vertical.append((x, min(y, b), max(y, b)))
            if y == b:
                horizontal.append((y, min(x, a), max(x, a)))
        pos = x, y
    if not horizontal or not vertical:
        raise ValueError("该丝印层没有可分析的正交轮廓，请直接检查 CAM")
    return scale, horizontal, vertical


def silk_crossings(text):
    scale, horizontal, vertical = strokes(text)
    return sorted({(x / scale, y / scale) for y, left, right in horizontal
                   for x, low, high in vertical if left < x < right and low < y < high})


def outlines(text, probe, side):
    """Identify closed rectangular outlines containing one origin, in board mm."""
    scale, horizontal, vertical = strokes(text)
    if probe["lengthUnit"] != "mil":
        raise ValueError("飞针坐标单位需为 mil")
    origins = {}
    components = probe["components"]
    for row in components["rows"]:
        part = dict(zip(components["fields"], row, strict=True))
        if part["LAYER"] == side:
            origins[part["COMPONENT_NAME"]] = (part["X_COORDINATE"] * .0254,
                                               part["Y_COORDINATE"] * .0254)
    edges = {}
    for x, lo, hi in sorted(vertical):
        spans = edges.setdefault(x, [])
        # Pro writes the two ends of one corner with sub-micron coordinate rounding.
        if spans and lo <= spans[-1][1] + scale * .001:
            spans[-1][1] = max(hi, spans[-1][1])
        else:
            spans.append([lo, hi])
    levels = {}
    for y, l, r in horizontal:
        levels.setdefault((l, r), set()).add(y)
    by_ref = {}
    for (l, r), ys in levels.items():
        for b, t in combinations(sorted(ys), 2):
            if all(any(lo <= b + scale * .001 and hi >= t - scale * .001
                       for lo, hi in edges.get(x, [])) for x in (l, r)):
                box = (l / scale, b / scale, r / scale, t / scale)
                hits = [ref for ref, (x, y) in origins.items()
                        if box[0] < x < box[2] and box[1] < y < box[3]]
                if len(hits) == 1:
                    by_ref.setdefault(hits[0], set()).add(box)
    return {ref: next(iter(boxes)) for ref, boxes in by_ref.items() if len(boxes) == 1}


def overlap_pairs(boxes):
    for a, b in combinations(sorted(boxes), 2):
        p, q = boxes[a], boxes[b]
        dx = min(p[2], q[2]) - max(p[0], q[0])
        dy = min(p[3], q[3]) - max(p[1], q[1])
        if dx >= 0 and dy >= 0:
            yield a, b, dx, dy


def candidates(spec):
    pairs = spec.get("pcb", {}).get("routing", {}).get("differentialPairs", [])
    paired = {p[k] for p in pairs for k in ("positive", "negative")}
    props = spec.get("netProps", {})
    for net, pins in spec["nets"].items():
        info = props.get(net, {})
        names = [net]
        for pin in pins:
            ref, num = pin.split(".", 1)
            names.append(spec.get("pinNames", {}).get(ref, {}).get(num, ""))
        label = " ".join(names).upper()
        if net in paired or re.search(r"USB|(?:^|[\s_])D(?:P|M|\+|-)(?:$|[\s_])", label):
            yield "差分已声明" if net in paired else "USB 候选，核实用途和差分覆盖", net
        if re.search(r"OSC|XTAL|XIN|XOUT", label) or any(
                re.match(r"^(?:Y|XTAL|X)\d+\.", pin, re.I) for pin in pins):
            yield "晶振候选，区分有源输出和无源反馈", net
        if info.get("kind") == "power" or "currentMa" in info or re.search(
                r"VBUS|VIN|VOUT|VBAT|(?:^|[\s_])SW(?:$|[\s_])", label):
            yield "载流候选", net


def describe(spec, routed):
    for category, name in candidates(spec):
        info = spec.get("netProps", {}).get(name, {})
        pins = spec["nets"][name]
        print(f"{category} · {name} · {len(pins)} 脚", *pins[:12])
        if category == "载流候选":
            print("  规格电流(mA)", info.get("currentMa", "待核"))
        lines = [s for s in routed["lines"] if s["net"] == name]
        if lines:
            length = sum(math.hypot(s["x1"] - s["x0"], s["y1"] - s["y0"]) for s in lines)
            print("  层", sorted({s["layer"] for s in lines}), f"直段合计 {length * .0254:.3f} mm",
                  f"最窄直段 {min(s['width'] for s in lines):.2f} mil",
                  "同网孔数", sum(v["net"] == name for v in routed["vias"]))
        else:
            print("  此步没有同名直段，查网名映射、铺铜和最终铜层")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("route", type=Path, help="本次运行 steps 内含 routed 的步骤 JSON")
    parser.add_argument("--gerber", type=Path)
    parser.add_argument("--silk", choices=["GTO", "GBO"], default="GTO")
    args = parser.parse_args()
    if args.route.resolve().parent != (args.run / "steps").resolve():
        parser.error("走线步骤与运行目录不一致")
    spec = json.loads((args.run / "spec.json").read_text(encoding="utf-8"))
    routed = json.loads(args.route.read_text(encoding="utf-8"))["output"]["routed"]
    print("仅供定位。直段总量包含分支，弧线和铺铜另查。逐端点复测最终铜线。")
    describe(spec, routed)
    if args.gerber:
        with zipfile.ZipFile(args.gerber) as archive:
            layer, = [n for n in archive.namelist() if n.upper().endswith("." + args.silk)]
            text = archive.read(layer).decode()
            points = silk_crossings(text)
            if "FlyingProbeTesting.json" in archive.namelist():
                probe = json.loads(archive.read("FlyingProbeTesting.json"))
                boxes = outlines(text, probe, {"GTO": "T", "GBO": "B"}[args.silk])
                print("可关联的矩形丝印框", len(boxes), "个。按飞针原点推断归属，须用封装和配接件实物尺寸确认。")
                for a, b, dx, dy in overlap_pairs(boxes):
                    print(f"  {a} / {b} 轮廓相交 X {dx:.3f} × Y {dy:.3f} mm，核对两侧外沿")
            else:
                print("包内缺少 FlyingProbeTesting.json，矩形归属待核")
        print(layer, "正交轮廓交点 (mm)，逐点核对所属封装及实体，另查文字、斜线和近邻间距")
        for x, y in points:
            print(f"  {x:.4f}, {y:.4f}")


if __name__ == "__main__":
    main()
