"""量两个实际焊盘之间的铜线中心线，按层报告，并列出该网其余中心线。单位 mm。"""
import argparse
from collections import defaultdict, deque
from itertools import count
from heapq import heapify, heappop, heappush
import json
import math
from pathlib import Path

from shapely import affinity
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

MIL = 0.0254
# 输入坐标单位 mil。此公差只消除编辑器浮点坐标旋转造成的舍入差异。
EPS = 1e-5


def land(p):
    w, h = p["w"], p["h"]
    kind = p["shape"].upper()
    if kind == "RECT":
        poly = box(-w/2, -h/2, w/2, h/2)
    elif kind in {"ROUND", "ELLIPSE"}:
        poly = affinity.scale(Point(0, 0).buffer(1), w/2, h/2, origin=(0,0))
    elif kind in {"OVAL","OBLONG"}:
        d = abs(w-h)/2
        xy = [(-d,0),(d,0)] if w>h else [(0,-d),(0,d)]
        poly = LineString(xy).buffer(min(w,h)/2)
    else:
        raise ValueError(f"焊盘形状 {kind} 需查 CAM")
    return affinity.translate(affinity.rotate(poly,p["rot"],origin=(0,0)),p["x"],p["y"])


def chunks(g):
    if g.is_empty:
        return
    if g.geom_type == "LineString":
        for a,b in zip(g.coords, list(g.coords)[1:]):
            if a != b:
                yield LineString([a,b])
    elif g.geom_type in {"MultiLineString", "GeometryCollection"}:
        for k in g.geoms:
            yield from chunks(k)


def measure(data, net, first, last, *, geometry=False):
    if any(f["net"] == net for f in data["fills"]):
        raise ValueError(f"{net} 含铺铜，中心线图无法确定完整电流路径")
    return measure_tracks(data, net, first, last, geometry=geometry)


def measure_tracks(data, net, first, last, *, geometry=False):
    """仅测走线、焊盘和过孔构成的唯一路径。并联铜面另作面积与连通复核。"""
    if net in data["arcNets"]:
        raise ValueError(f"{net} 有未建模的圆弧，请量实际 CAM")
    layers = data["copper"]
    terminals = {r+"."+p["num"]: p for r,a in data["pads"].items() for p in a["pads"] if p["net"] == net}
    if first == last or first not in terminals or last not in terminals:
        raise ValueError(f"请选择该网上不同的实际焊盘。现有 {sorted(terminals)}")
    polygons = {r:land(p) for r,p in terminals.items()}
    vias = [v for v in data["vias"] if v["net"] == net]
    if any(v["type"] != 0 for v in vias):
        raise ValueError("盲埋孔层跨度需查 CAM")
    tracks = [t for t in data["lines"] if t["net"] == net]
    graph = defaultdict(dict)
    def edge(a,b,length,layer):
        if a != b:
            graph[a][b] = (length,layer)
            graph[b][a] = (length,layer)
    def node(layer, pt):
        return (layer,round(pt[0],5),round(pt[1],5))
    total = defaultdict(float)
    for layer in layers:
        ps = {r:poly for r,poly in polygons.items() if terminals[r]["tht"] or terminals[r]["layer"] == layer}
        via_points = [Point(v["x"], v["y"]) for v in vias]
        ls = [LineString([(t["x0"],t["y0"]),(t["x1"],t["y1"])]) for t in tracks if t["layer"] == layer]
        for ln in chunks(unary_union(ls).difference(unary_union(list(ps.values())))):
            pos = sorted({0.0,ln.length,*[ln.project(p) for p in via_points if p.distance(ln) < EPS]})
            for beg,end in zip(pos,pos[1:]):
                points = [ln.interpolate(x) for x in (beg,end)]
                nodes = [node(layer,p.coords[0]) for p in points]
                edge(*nodes,end-beg,layer)
                total[layer] += end-beg
                for nd,p in zip(nodes,points):
                    for r,poly in ps.items():
                        if poly.distance(p) < EPS:
                            edge(nd,("pad",r),0,None)
                    for i,v in enumerate(via_points):
                        if v.distance(p) < EPS:
                            edge(nd,("via",i),0,None)
        for i,pt in enumerate(via_points):
            for r,poly in ps.items():
                if poly.distance(pt)<EPS:
                    edge(("via",i),("pad",r),0,None)
    a,b = ("pad",first),("pad",last)
    parent={a:None}; todo=deque([a])
    while todo:
        u=todo.popleft()
        for v in graph[u]:
            if v not in parent:
                parent[v]=u;todo.append(v)
    if b not in parent:
        raise ValueError(f"回读中心线无法连通 {first}、{last}。请查铜宽接触、器件内部连接与 CAM")
    path=[];v=b
    while v is not None:
        path.append(v);v=parent[v]
    path.reverse()
    # 仅当所选路径本身唯一时给出长度。其它支路上的独立闭环不影响这两端的结果。
    measured=defaultdict(float)
    for u,v in zip(path,path[1:]):
        seen={u}; todo=deque([u])
        while todo:
            k=todo.popleft()
            for nb in graph[k]:
                if k==u and nb==v:
                    continue
                if nb not in seen:
                    seen.add(nb);todo.append(nb)
        if v in seen:
            raise ValueError(f"{first} 至 {last} 有多条实际铜路径；请分别追踪环路")
        length,ly=graph[u][v]
        if ly is not None:
            measured[ly]+=length
    # Distance along the actual conductor from each other contact to this specific through path.
    # Zero-weight pad edges join traces in copper. A coincident XY on two SMD layers stays separate.
    seq=count()
    distances={u:0.0 for u in path}
    frontier=[(0.0,next(seq),u) for u in path]
    heapify(frontier)
    while frontier:
        dist,_,u=heappop(frontier)
        if dist!=distances[u]:continue
        for v,(length,layer) in graph[u].items():
            trial=dist+length
            if v not in distances or trial<distances[v]:
                distances[v]=trial
                heappush(frontier,(trial,next(seq),v))
    leads={r:round(distances[("pad",r)]*MIL,4) for r in sorted(terminals)
           if r not in (first,last) and ("pad",r) in distances}
    details = {}
    if geometry:
        # Preserve physical segment widths for the existing layer, gap and reference-plane checks.
        segments = []
        for u,v in zip(path,path[1:]):
            length,ly = graph[u][v]
            if ly is None:
                continue
            x0,y0 = u[1:]
            x1,y1 = v[1:]
            ends = (Point(x0,y0),Point(x1,y1))
            widths = []
            for tr in tracks:
                if tr["layer"] != ly:
                    continue
                original = LineString([(tr["x0"],tr["y0"]),(tr["x1"],tr["y1"])])
                if all(original.distance(point) <= EPS*2 for point in ends):
                    widths.append(tr["width"])
            if not widths:
                raise ValueError(f"{net} 的裁切铜线段缺少可核对的原始线宽，层 {ly}、位置 {(x0,y0)}")
            segments.append(dict(net=net,layer=ly,x0=x0,y0=y0,x1=x1,y1=y1,width=max(widths)))
        ids = [node[1] for node in path if node[0]=="via"]
        details = {"geometry":{"tracks":segments,"vias":[vias[i] for i in ids],"viaIndices":ids,
                   "padOrder":[node[1] for node in path if node[0]=="pad"],
                   "totalCenterlineMil":sum(total.values()),"totalVias":len(vias)}}
    return {**details,"net":net,"from":first,"to":last,"padBranchMm":leads,"landEdgeToEdgeMm":round(sum(measured.values())*MIL,4),
            "byEditorLayerMm":{k:round(v*MIL,4) for k,v in measured.items()},
            "throughViasOnPath":sum(n[0]=="via" for n in path),"otherCenterlinesMm":round((sum(total.values())-sum(measured.values()))*MIL,4),
            "padsOnNetwork":sorted(terminals),"unreachedPads":sorted(r for r in terminals if ("pad",r) not in parent),
            "widthsMil":sorted({t["width"] for t in tracks}),
            "scope":"实际直线铜段的二维中心线，扣除焊盘内部。未计过孔桶身与器件内部；线距、阻抗、参考地、支线及断开的几何需分别评审。"}

def receptacle_paths(data, ref, dp_end, dm_end, *, geometry=False):
    """比较 USB 2.0 Type-C 母座两个插向。从板侧标准触点追到下一对器件焊盘。"""
    nt = {}
    for p in data["pads"][ref]["pads"]:
        if p["num"] in {"A6", "B6", "A7", "B7"}:
            if p["num"] in nt:
                raise ValueError(f"{ref}.{p['num']} 有多个实体焊盘；请按实际封装分别追踪")
            nt[p["num"]] = p["net"]
    for a, b in (("A6", "B6"), ("A7", "B7")):
        if a not in nt or b not in nt or not nt[a] or nt[a] != nt[b]:
            raise ValueError(f"{ref}.{a}/{b} 应为同一已连接网络；请核对连接器端子图与网表")
    if nt["A6"] == nt["A7"]:
        raise ValueError(f"{ref} 的 D+ 与 D− 短接")
    spans = {}
    for side, n, end in (("DP", "6", dp_end), ("DM", "7", dm_end)):
        a, b, net = f"{ref}.A{n}", f"{ref}.B{n}", nt[f"A{n}"]
        if end.rsplit(".", 1)[0] == ref:
            raise ValueError("终点需为连接器之外的同网器件焊盘")
        spans[side] = {}
        for key, p, q in (("bridge", a, b), ("A", a, end), ("B", b, end)):
            try:
                spans[side][key] = measure(data, net, p, q, geometry=geometry and key in ("A","B"))
            except ValueError as error:
                spans[side][key] = {"from":p, "to":q, "error":str(error)}
    faces = {}
    errors = [v["error"] for side in spans.values() for v in side.values() if "error" in v]
    for face in ("A", "B"):
        p, n = (spans[side][face] for side in ("DP", "DM"))
        if "error" in p or "error" in n:
            continue
        faces[face] = {"planarSkewMm": round(abs(p["landEdgeToEdgeMm"] - n["landEdgeToEdgeMm"]), 4),
                       "viaCounts": [p["throughViasOnPath"], n["throughViasOnPath"]]}
    return {"connector": ref, "spans": spans, "orientations": faces, "measurementErrors": errors,
             "howToReadBranches": "bridge 只量同极短接。此时到下游保护器或串阻的 padBranchMm 往往是正常主线。"
                                 "核对保护支线时把终点选在保护器之后的最后一对同网焊盘，分别看 A 和 B 的 padBranchMm。"
                                 "必经保护焊盘位于这两条实际路径上时，对应支线长度为 0。",
            "scope": "PCB 直线中心线，扣除焊盘内部，不计孔桶。每个插向分别量到指定的终点焊盘。"
                     "跨器件后续走线、有效线距、参考地、两面阻抗及实物通信仍需单独验证。"}

def pad_exits(data, net, pins):
    """从所选焊盘边缘向外量真实铜线，保留每个出口的层、宽度、坐标和首段长度。"""
    out=[]
    for name in pins:
        ref,num=name.rsplit(".",1)
        selected=[p for p in data["pads"][ref]["pads"] if p["num"]==num and p["net"]==net]
        if len(selected)!=1:
            raise ValueError(f"{name} 在 {net} 上匹配 {len(selected)} 个焊盘，需查原生焊盘编号")
        pad,=selected
        poly=land(pad)
        rows=[]
        for line in data["lines"]:
            if line["net"]!=net or not (pad["tht"] or line["layer"]==pad["layer"]):
                continue
            copper=LineString([(line["x0"],line["y0"]),(line["x1"],line["y1"])])
            if copper.is_empty or copper.distance(poly)>EPS:
                continue
            for segment in chunks(copper.difference(poly)):
                ends=list(segment.coords)
                for i,xy in enumerate(ends):
                    if Point(xy).distance(poly.boundary)<=EPS and not poly.covers(Point(ends[1-i])):
                        rows.append({"layer":line["layer"],"widthMil":line["width"],
                                     "edgeMm":[round(v*MIL,5) for v in xy],
                                     "nextVertexMm":[round(v*MIL,5) for v in ends[1-i]],
                                     "firstSegmentMm":round(segment.length*MIL,5)})
        rows.sort(key=lambda row:(row["widthMil"],row["layer"],row["edgeMm"]))
        out.append({"pad":name,"trackExits":rows,"viaCentersInLand":[[round(v["x"]*MIL,5),round(v["y"]*MIL,5)]
                    for v in data["vias"] if v["net"]==net and poly.covers(Point(v["x"],v["y"]))]})
    return {"net":net,"pads":out,"sameNetFillLayers":sorted({f["layer"] for f in data["fills"] if f["net"]==net}),
            "containsArcs":net in data["arcNets"],
            "scope":"所选焊盘的直线中心线出口。并行分流、覆铜、焊盘铜皮侧面相接和过孔载流需从 CAM 与负载工况另行核对。"}

def run_readback(directory):
    """Read one native build's pad geometry, actual layer order and routed tracks at pcb_route or pcb_reroute."""
    steps=Path(directory)/"steps"
    def output(name):
        found=list(steps.glob(f"*_{name}.json"))
        if len(found)!=1:
            raise ValueError(f"{directory} 中应有唯一的原生 {name} 步骤，实际 {len(found)} 项。请选择一份完整的布线运行。")
        return json.loads(found[0].read_text(encoding="utf-8"))["output"]
    copper=output("pcb_stackup")["copper"]
    first=list(steps.glob("*_pcb_route.json"))
    repeat=list(steps.glob("*_pcb_reroute.json"))
    if len(first)+len(repeat)!=1:
        raise ValueError(f"{directory} 中应有唯一的 pcb_route 或 pcb_reroute，实际 {len(first)+len(repeat)} 项")
    if repeat:
        # 原位布线的焊盘自带形状，和回读走线使用同一编辑器绝对坐标。
        pads=output("pcb_pads")["pads"]
        routed=output("pcb_reroute")
        routed={**routed, "fills":output("pcb_repour")["fills"]}
        for ref,part in pads.items():
            for pad in part["pads"]:
                if not pad.get("shape"):
                    raise ValueError(f"{ref}.{pad['num']} 缺少原生焊盘形状")
    else:
        footprints=output("pcb_prepare")["footprints"]
        pads=output("pcb_apply")["pads"]
        routed=output("pcb_route")
        for ref, part in pads.items():
            geometries=defaultdict(set)
            for native in footprints[ref]["pads"]:
                geometries[str(native["num"])].add(native["shape"])
            for pad in part["pads"]:
                shapes=geometries[str(pad["num"])]
                if len(shapes)!=1:
                    raise ValueError(f"{ref}.{pad['num']} 在原生封装中有 {len(shapes)} 种形状；请复核原生铜盘。")
                pad["shape"],=shapes
    shape=routed["routed"]
    return {"pads":pads,"fills":routed["fills"],"copper":copper,"arcNets":sorted({a["net"] for a in shape["arcs"]}),
            "lines":shape["lines"],"vias":shape["vias"]}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("readback","net"):
        p.add_argument(k)
    p.add_argument("pins",nargs="+")
    p.add_argument("--pad-exits",action="store_true",help="量各焊盘出线宽度及首段长度")
    a=p.parse_args()
    if not a.pad_exits and len(a.pins)!=2:p.error("追踪长度需要起点和终点两个焊盘")
    try:
        source=Path(a.readback)
        if source.is_dir():
            pcb=run_readback(source)
        else:
            data=json.loads(source.read_text(encoding="utf-8"))
            pcb=data["output"] if "output" in data else data
        result=pad_exits(pcb,a.net,a.pins) if a.pad_exits else measure(pcb,a.net,*a.pins)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except ValueError as exc:
        p.exit(1,f"{exc}\n")
