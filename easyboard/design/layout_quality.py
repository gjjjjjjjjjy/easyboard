"""可比较的排布数据。只衡量候选，板框空白可能来自必要的机构或电气净空。"""
from itertools import combinations
from math import dist

from .critical import critical_paths


def largest_space(frames, board):
    """扫过外框的垂直边，直方图栈求最大连续空矩形。"""
    w,h = board
    xs = sorted({0,w} | {x for b in frames for x in (b[0],b[2]) if 0 < x < w})
    ys = sorted({0,h} | {y for b in frames for y in (b[1],b[3]) if 0 < y < h})
    idx = {v:i for i,v in enumerate(ys)}
    left = [0]*(len(ys)-1)
    best, rect = 0, None
    for a,b in zip(xs,xs[1:]):
        for x0,y0,x1,y1 in frames:
            if x0 >= b or x1 <= a or y1 <= 0 or y0 >= h:
                continue
            for i in range(idx[max(0,y0)],idx[min(h,y1)]):
                left[i] = b
        stack = []
        for i,lx in enumerate([*left,b]):
            start = i
            while stack and stack[-1][1] < lx:
                start,prior = stack.pop()
                area = (ys[i]-ys[start])*(b-prior)
                if area > best:
                    best = area
                    rect = [prior,ys[start],b,ys[i]]
            if not stack or stack[-1][1] != lx:
                stack.append((start,lx))
    return {"rectMm":[round(v*.0254,2) for v in rect] if rect else None,
            "areaMm2":round(best*.0254**2,2), "percent":round(100*best/(w*h),2)}


def layout_quality(spec, plan, pads, assembly):
    board = plan["boardMil"]
    paths = critical_paths(spec)
    nets = set(paths["fast"]) | set(paths["usb"]) | set(spec.differential_nets)
    nets.update(n for g in paths["clocks"] for n in g["legs"])
    pins = {r+"."+p["num"]:(p["x"],p["y"]) for r,c in pads.items() for p in c["pads"]}
    fixed = {r for r,v in spec.pcb_placement.items() if "atMm" in v}
    spans = {}
    for net in sorted(nets):
        stations = spec.nets[net]
        if len(stations) < 2 or any(k not in pins for k in stations):
            spans[net] = {"unmeasured":stations}
            continue
        length,a,b = max((dist(pins[p],pins[q]),p,q) for p,q in combinations(stations,2))
        spans[net] = dict(mm=round(.0254*length,3), endpoints=[a,b],
                          fixed=sorted({ep.split(".")[0] for ep in stations} & fixed))
    edges = {}
    for p in plan["placements"]:
        if "edge" in p:
            edge = p["edge"]
            axis = "x" if edge in ("top","bottom") else "y"
            edges.setdefault(edge,[]).append(dict(ref=p["ref"],alongMm=round(p[axis]*.0254,3),rotation=p["rotation"]))
    for items in edges.values():
        items.sort(key=lambda item:item["alongMm"])
    return dict(areaMm2=round(board[0]*board[1]*.0254**2,2),
                largestSpace=largest_space(list(assembly["envelopesMil"].values()),board),
                criticalSpans=spans, edgeRows=edges, fixed=sorted(fixed),
                unverified=sorted(set(assembly["missing"]+assembly["missingSilk"])))
