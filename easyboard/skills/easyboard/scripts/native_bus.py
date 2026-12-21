"""按接口比较嘉立创原生工程中各网络的平面线长、用层与过孔。"""
import argparse
import json
from pathlib import Path
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from math import atan2, degrees, hypot, isfinite, radians, sin

if __package__:
    from .native_pours import board_records
else:
    from native_pours import board_records


def length_mm(segment, arc):
    chord = hypot(segment["endX"] - segment["startX"], segment["endY"] - segment["startY"]) * 0.0254
    if not arc:
        return chord
    angle = abs(segment["angle"])
    if chord == 0 or not 0 < angle < 360:
        raise ValueError(f"无法从弦长与圆心角量弧长 {segment}")
    half = radians(angle) / 2
    return chord * half / sin(half)


def measure(path, pcb=None):
    data = board_records(path, pcb, ("LAYER", "LINE", "ARC", "VIA", "PAD_NET", "POUR"))
    active = sorted(x["layerId"] for x in data["LAYER"].values()
                    if x["use"] and x["layerType"] in ("SIGNAL", "PLANE"))
    layers = {key: i for i, key in enumerate([1, *active, 2], 1)}
    tracks = defaultdict(Counter)
    holes = defaultdict(Counter)
    pads = Counter(x["padNet"] for x in data["PAD_NET"].values())
    pours = {x["netName"] for x in data["POUR"].values()}
    for kind in ("LINE", "ARC"):
        for item in data[kind].values():
            length = length_mm(item, kind == "ARC")
            if not isfinite(length):
                raise ValueError(f"走线长度无效 {item}")
            tracks[item["netName"]][layers[item["layerId"]]] += length
    for item in data["VIA"].values():
        holes[item["netName"]][item["centerX"], item["centerY"]] += 1
    return {n: (tracks[n], holes[n], pads[n], n in pours)
            for n in (set(pads) | set(tracks) | set(holes) | pours) if n}


def select(board, patterns):
    group = set()
    for pattern in patterns:
        matches = {pattern} if pattern in board else {n for n in board if fnmatchcase(n, pattern)}
        if not matches:
            raise ValueError(f"找不到与 {pattern} 匹配的网络")
        group.update(matches)
    if len(group) < 2:
        raise ValueError("请选同一配长组至少两根网络")
    return sorted(group)


def report(boards, patterns):
    nets = select(boards[0], patterns)
    if any(select(b, patterns) != nets for b in boards[1:]):
        raise ValueError("两版组内网名不同，请确认接口或逐网指定")
    for index, board in enumerate(boards):
        totals = []
        yield f"第 {index+1} 版  {' '.join(patterns)}"
        for n in nets:
            tracks, vias, pads, poured = board[n]
            total = sum(tracks.values())
            if not tracks:
                raise ValueError(f"{n} 缺少直线或圆弧，需核对实铜")
            layers = " ".join(f"L{k}={tracks[k]:.3f}" for k in sorted(tracks))
            note = ""
            if index:
                old = boards[index-1][n][1]
                if vias != old:
                    note = f" 孔位新增 {sum((vias-old).values())} 移除 {sum((old-vias).values())}"
            if pads == 2 and not poured:
                totals.append(total)
            else:
                note += f" {pads} 个焊盘，含铺铜={poured}，请按端点复量"
            yield f"{n}  {total:.4f} mm  {sum(vias.values())} 孔  {layers}{note}"
        if len(totals) == len(nets):
            yield f"组内平面总长极差 {max(totals)-min(totals):.4f} mm"


def copper_z(data):
    """按回读的物理顺序累加多张介质，返回每层铜中面的毫米坐标。"""
    stack = data["physicalStackup"]
    if stack["unit"] not in ("mil", "mm"):
        raise ValueError("物理叠层厚度单位应为 mil 或 mm")
    scale = {"mil": 0.0254, "mm": 1.0}[stack["unit"]]
    height = 0.0
    levels = {}
    insulated = False
    for row in stack["layers"]:
        if row["kind"] not in {"copper", "dielectric"}:
            continue
        thickness = row["thickness"] * scale
        if not isfinite(thickness) or thickness <= 0:
            raise ValueError("物理叠层厚度无效")
        if row["kind"] == "copper":
            if (levels and not insulated) or row["layerId"] in levels:
                raise ValueError("铜层间缺介质或铜层重复")
            levels[row["layerId"]] = height + thickness / 2
        insulated = row["kind"] == "dielectric"
        height += thickness
    if list(levels) != data["copper"]:
        raise ValueError("物理叠层与实际铜层顺序不同")
    return levels


def endpoint_path(data, net, refs, levels):
    if len(set(refs)) != 2:
        raise ValueError("请选择两个不同的端点位号")
    if __package__:
        from .trace_span import measure as trace
    else:
        from trace_span import measure as trace

    pins = []
    for ref in refs:
        contacts = [p for p in data["pads"][ref]["pads"] if p["net"] == net]
        if len(contacts) != 1:
            raise ValueError(f"{net} 在 {ref} 有 {len(contacts)} 个触点，请指定实际引脚分段量测")
        pins.append(f"{ref}.{contacts[0]['num']}")
    path = trace(data, net, *pins, geometry=True)
    if path["unreachedPads"]:
        raise ValueError(f"{net} 存在未追通焊盘 {path['unreachedPads']}")
    geometry = path["geometry"]
    tracks = geometry["tracks"]
    if not tracks:
        raise ValueError(f"{net} 缺少盘间走线")
    jumps = [(a, b) for a, b in zip(tracks, tracks[1:]) if a["layer"] != b["layer"]]
    if len(jumps) != len(geometry["vias"]):
        raise ValueError(f"{net} 换层点和过孔无法逐一对应")
    vertical = 0.0
    for (a, b), via in zip(jumps, geometry["vias"]):
        for x, y in ((a["x1"], a["y1"]), (b["x0"], b["y0"])):
            if hypot(x - via["x"], y - via["y"]) > .00002:
                raise ValueError(f"{net} 换层点与过孔中心不同")
        vertical += abs(levels[a["layer"]] - levels[b["layer"]])

    def heading(line, sign):
        return round(degrees(atan2(sign * (line["y1"] - line["y0"]), sign * (line["x1"] - line["x0"]))), 1)

    return dict(net=net, pins=pins, padOrder=geometry["padOrder"], exitDeg=[heading(tracks[0], 1), heading(tracks[-1], -1)],
                planarMm=path["landEdgeToEdgeMm"], viaMm=vertical, viaCount=len(jumps),
                lengthMm=path["landEdgeToEdgeMm"] + vertical, branches=path["padBranchMm"])


def endpoint_report(data, patterns, refs):
    nets = select({p["net"] for c in data["pads"].values() for p in c["pads"] if p["net"]}, patterns)
    levels = copper_z(data)
    rows = [endpoint_path(data, n, refs, levels) for n in nets]
    for r in rows:
        yield (f"{r['net']} {'→'.join(r['padOrder'])} 盘间 {r['planarMm']:.4f} mm + "
               f"{r['viaCount']} 孔有效跨度 {r['viaMm']:.4f} mm = {r['lengthMm']:.4f} mm "
               f"两端向外 {r['exitDeg']}° 平面支路 mm {r['branches']}")
    lengths = [r["lengthMm"] for r in rows]
    yield f"组内盘间几何长度极差 {max(lengths)-min(lengths):.4f} mm"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", help="原生板文件，--between 模式用 signalIntegrity=true 的 pcb_pads 回读 JSON")
    parser.add_argument("--between", nargs=2, metavar=("发端位号", "收端位号"), help="沿同次回读的实铜分离支路并量换层跨度")
    parser.add_argument("after", nargs="?")
    parser.add_argument("--pcb", help="首版 PCB UUID")
    parser.add_argument("--after-pcb", help="第二版 PCB UUID")
    parser.add_argument("--group", action="append", nargs="+", required=True, help="一组网名或通配符，分组重复使用")
    args = parser.parse_args()
    if args.between:
        if args.after or args.pcb or args.after_pcb:
            parser.error("--between 每次使用一份 PCB 回读")
        data = json.loads(Path(args.before).read_text(encoding="utf-8"))
        print("按实际路径扣除焊盘内部，加铜层中面间跨度。支路单列。未计封装与各层传播时延。")
        for patterns in args.group:
            print(*endpoint_report(data, patterns, args.between), sep="\n")
        return
    boards = [measure(args.before, args.pcb)]
    if args.after:
        boards.append(measure(args.after, args.after_pcb))
    print("直线和圆弧按全网累计，含支路。各层按板面顺序列出。孔壁、器件和传播时延另核。")
    for patterns in args.group:
        print(*report(boards, patterns), sep="\n")


if __name__ == "__main__":
    main()
