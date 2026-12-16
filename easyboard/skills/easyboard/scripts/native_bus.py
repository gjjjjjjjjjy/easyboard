"""按接口比较嘉立创原生工程中各网络的平面线长、用层与过孔。"""
import argparse
from collections import Counter, defaultdict
from fnmatch import fnmatchcase
from math import hypot, isfinite, radians, sin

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before")
    parser.add_argument("after", nargs="?")
    parser.add_argument("--pcb", help="首版 PCB UUID")
    parser.add_argument("--after-pcb", help="第二版 PCB UUID")
    parser.add_argument("--group", action="append", nargs="+", required=True, help="一组网名或通配符，分组重复使用")
    args = parser.parse_args()
    boards = [measure(args.before, args.pcb)]
    if args.after:
        boards.append(measure(args.after, args.after_pcb))
    print("直线和圆弧按全网累计，含支路。各层按板面顺序列出。孔壁、器件和传播时延另核。")
    for patterns in args.group:
        print(*report(boards, patterns), sep="\n")


if __name__ == "__main__":
    main()
