"""量两个实际焊盘之间的铜线中心线，按层报告，并列出该网其余中心线。单位 mm。"""
import argparse
from collections import defaultdict, deque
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


def measure(data, net, first, last):
    if net in data["arcNets"]:
        raise ValueError(f"{net} 有未建模的圆弧，请量实际 CAM")
    if any(f["net"] == net for f in data["fills"]):
        raise ValueError(f"{net} 通过铺铜连接，中心线图不能量该路径")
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
    return {"net":net,"from":first,"to":last,"landEdgeToEdgeMm":round(sum(measured.values())*MIL,4),
            "byEditorLayerMm":{k:round(v*MIL,4) for k,v in measured.items()},
            "throughViasOnPath":sum(n[0]=="via" for n in path),"otherCenterlinesMm":round((sum(total.values())-sum(measured.values()))*MIL,4),
            "padsOnNetwork":sorted(terminals),"unreachedPads":sorted(r for r in terminals if ("pad",r) not in parent),
            "widthsMil":sorted({t["width"] for t in tracks}),
            "scope":"实际直线铜段的二维中心线，扣除焊盘内部。未计过孔桶身与器件内部；线距、阻抗、参考地、支线及断开的几何需分别评审。"}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("readback","net","first","last"):
        p.add_argument(k)
    a=p.parse_args();data=json.loads(Path(a.readback).read_text())
    try:
        print(json.dumps(measure(data["output"] if "output" in data else data,a.net,a.first,a.last),ensure_ascii=False,indent=2))
    except ValueError as exc:
        p.exit(1,f"{exc}\n")
