"""已经验证的 USB 2.0 外层差分微带。几何单位 mil，长度报告用 mm。"""
from __future__ import annotations

from collections import defaultdict
from itertools import product
import math

from .clearance import DRC_BASE, TRACK_CLEAR, VIA_CLEAR
from .direct_route import Obstacles
from .ground import VIA_DIA, _pad_box, _pt_seg
from ..fab import profile
from .netclass import reference_ground
from .stackup import USB2_OUTER_GEOMETRY, routing_stack
from .stitching import Copper, EDGE_IN, MM, _hulls, _inside

WIDTH_TOL = 0.05
GAP_TOL = 1.0  # 极速引擎网格与 EDA 读回的几何量化余量
SAMPLE = 0.05 * MM
VIA_ESCAPE = 1.2 * MM
PAD_ESCAPE = 2 * MM
PAD_ANTIPAD_MARGIN = 0.4 * MM  # 正片参考层的通孔焊盘避空，仅限焊盘自身邻域
RETURN_LIMIT = 200.0  # TI SLLA414A 3.5，信号孔至回流孔的中心距
MIRROR_TOL = 0.5 * MM
COPLANAR_CLEAR = 16.0  # 专项估算中，同层铜距 ≥ 16 mil 对长直段的影响小于 0.5 Ω


def plan_pairs(spec, pads: dict, stack: dict, ground: str | None) -> tuple[dict, ...]:
    if not spec.differential_pairs:
        return ()
    width, gap = USB2_OUTER_GEOMETRY[spec.stackup_name]
    references = {stack["copper"][0]: stack["groundPlanes"][0], stack["copper"][-1]: stack["groundPlanes"][-1]}
    by_pin = {f"{ref}.{p['num']}": p for ref, comp in pads.items() for p in comp["pads"]}
    result = []
    for pair in spec.differential_pairs:
        endpoints = [list(side) for side in zip(*pair.path)] if pair.path else [spec.nets[n] for n in (pair.positive,pair.negative)]
        if pair.tap:
            endpoints = [[pin for pin in side if pin != pair.tap.pin] for side in endpoints]
        lands = [[by_pin.get(pin) for pin in ends] for ends in endpoints]
        if any(None in terminals for terminals in lands):
            raise ValueError(f"{pair.name} 的端点焊盘缺失：{endpoints}")
        nets = [[pad["net"] for pad in terminals] for terminals in lands]
        if any(not side[0] or len(set(side))!=1 or ground in side for side in nets) or nets[0][0] == nets[1][0]:
            raise ValueError(f"{pair.name} 的 PCB 网络未正确导入：{nets}")
        result.append({"name": pair.name, "router":pair.router, "positive": nets[0][0], "negative": nets[1][0], "pads": lands,
                       "widthMil": width, "gapMil": gap, "maxSkewMm": pair.max_skew_mm,
                       "references": references, "targetOhm": 90, "endpoints": endpoints,
                       "terminalLayers": (pair.start_layer, pair.end_layer)})
        if pair.tap:
            tap = pair.tap
            pad, host = by_pin.get(tap.pin), by_pin[tap.at]
            if pad is None or pad["net"] != host["net"]:
                raise ValueError(f"{pair.name} 支线 {tap.pin} 与 {tap.at} 实际网络不符")
            if pad["tht"] or host["tht"] or pad["layer"] != host["layer"] or pad["layer"] not in references:
                raise ValueError(f"{pair.name} 端点支线需要同一外层的两个贴片焊盘")
            result[-1]["terminalTap"] = dict(pin=tap.pin, at=tap.at, maxMm=tap.max_mm, pad=pad, host=host)
    return tuple(result)


def pair_breakouts(pairs, pads, props, ground):
    """同一封装的差分端点之间，找需要供电或回流的顶层贴片脚。"""
    signals, supply_pins = [], set()
    for pair in pairs:
        ground_boxes = set()
        for (p, n), (positive, negative) in zip(zip(*pair["pads"]), zip(*pair["endpoints"])):
            ref = positive.split(".")[0]
            if ref != negative.split(".")[0] or any(x["layer"] != 1 or x["tht"] for x in (p,n)):
                continue
            a, b = _point(p), _point(n)
            for land in pads[ref]["pads"]:
                net = land["net"]
                if land["layer"] != 1 or land["tht"] or land in (p, n) or _pt_seg(_point(land), a, b) > .5:
                    continue
                if ground and net == ground:
                    ground_boxes.add(_pad_box(land))
                elif net in props and props[net]["kind"] == "power":
                    supply_pins.add(f"{ref}.{land['num']}")
        signals.append(dict(pair, groundBoxes=ground_boxes))
    return signals, supply_pins


def _legs(pair):
    """中间站为真实焊盘。先按空间顺序逐段画，验收仍追整条网络。"""
    ps,ns=pair["pads"]
    for i in range(len(ps)-1):
        yield {**pair,"pads":[ps[i:i+2],ns[i:i+2]],"endpoints":[s[i:i+2] for s in pair["endpoints"]],
               "endsAtTerminal": i+2==len(ps),
               "launchClearanceMil":pair.get("launchClearanceMil",0.0) if i==0 else 0.0,
               "terminalLayers":(pair["terminalLayers"][0] if i==0 else None,
                                 pair["terminalLayers"][1] if i+2==len(ps) else None)}


def _point(v: dict) -> tuple[float, float]:
    return v["x"], v["y"]


def _ends(line: dict) -> tuple[tuple[float, float], tuple[float, float]]:
    return (line["x0"], line["y0"]), (line["x1"], line["y1"])


def _path(net: str, pads: list[dict], lines: list[dict], vias: list[dict], layers: tuple[int, ...]) -> tuple[list[dict], list[dict]]:
    """沿实际铜线端点和通孔遍历一条完整路径，保留两端至换层点的顺序。"""
    graph = defaultdict(list)
    tracks = [line for line in lines if line["net"] == net]
    holes = [v for v in vias if v["net"] == net]

    def join(a, b, kind, item):
        graph[a].append((b, kind, item))
        graph[b].append((a, kind, item))

    def node(layer, xy):
        return layer, round(xy[0], 1), round(xy[1], 1)

    for t in tracks:
        a, b = _ends(t)
        join(node(t["layer"], a), node(t["layer"], b), "track", t)
    for v in holes:
        if v["type"] != 0:
            raise ValueError(f"{net} 使用了未验证的盲埋孔")
        join(*(node(layer, _point(v)) for layer in layers), "via", v)
    ends = [nd for nd, neighbours in graph.items() if len(neighbours) == 1]
    if len(ends) != 2 or any(len(neighbours) > 2 for neighbours in graph.values()):
        raise ValueError(f"{net} 需要从两个端点形成一条连续且无分支的路径")

    def reaches(nd, pad):
        x0, y0, x1, y1 = _pad_box(pad)
        layer, x, y = nd
        return (pad["tht"] or pad["layer"] == layer) and x0 - 0.1 <= x <= x1 + 0.1 and y0 - 0.1 <= y <= y1 + 0.1

    start, end = ends if reaches(ends[0], pads[0]) else ends[::-1]
    if not reaches(start, pads[0]) or not reaches(end, pads[-1]):
        raise ValueError(f"{net} 的走线路径未到达指定焊盘")
    prev, current = None, start
    ordered_tracks, ordered_vias = [], []
    position=0
    visited_stops=[]
    while current != end:
        nxt, kind, item = next(edge for edge in graph[current] if edge[0] != prev)
        if kind=="track" and len(pads)>2:
            a,b=current[1:],nxt[1:]
            length=math.dist(a,b)
            if length>0:
                for index,pad in enumerate(pads[1:-1],1):
                    if (pad["tht"] or pad.get("layer",1)==current[0]) and _pt_seg(_point(pad),a,b)<=0.15:
                        offset=math.dist(a,_point(pad))
                        visited_stops.append((position+offset,index))
            position+=length
        (ordered_tracks if kind == "track" else ordered_vias).append(item)
        prev, current = current, nxt
    sequence=[]
    for _,i in sorted(visited_stops):
        if not sequence or i!=sequence[-1]:sequence.append(i)
    if sequence!=list(range(1,len(pads)-1)):
        raise ValueError(f"{net} 实际中心线未按声明次序经过中间焊盘中心")
    if len(ordered_tracks) != len(tracks) or len(ordered_vias) != len(holes):
        raise ValueError(f"{net} 存在额外铜线或过孔")
    return ordered_tracks, ordered_vias


def _tap_clear(tap, points, width, trunk):
    """分支与同极主线的铜只在指定端点焊盘重合。"""
    try:
        from shapely.geometry import LineString
        from ..skills.easyboard.scripts.trace_span import land
    except ModuleNotFoundError as exc:
        if exc.name != "shapely":
            raise
        raise ValueError("terminalTap 需安装 easyboard[cam] 以测量支线与主线接触区") from exc
    host = tap["host"]
    branch = LineString(points).buffer(width/2)
    if 'shape' not in host or 'rot' not in host:
        raise ValueError('terminalTap 需要端点实际焊盘形状和角度')
    host_shape = land(host)
    for t in trunk:
        if t["net"] == host["net"] and t["layer"] == host["layer"]:
            common = branch.intersection(LineString(_ends(t)).buffer(t["width"]/2))
            if not common.is_empty and not host_shape.covers(common):
                return False
    return True


def _read_tap(pair, lines):
    """从声明的支线焊盘独立回溯到主线端点，主线仍按原来的无分支规则检查。"""
    tap = pair["terminalTap"]
    pad, host = tap["pad"], tap["host"]
    net, layer = pad["net"], pad["layer"]
    def key(pos):
        return tuple(round(v, 1) for v in pos)
    adj = defaultdict(list)
    for index, line in enumerate(lines):
        if line["net"] == net and line["layer"] == layer:
            p,q = _ends(line)
            adj[key(p)].append((index,q))
            adj[key(q)].append((index,p))
    points = [_point(pad)]
    used = set()
    length = 0.0
    while key(points[-1]) != key(_point(host)):
        choices = [(i,q) for i,q in adj[key(points[-1])] if i not in used]
        if len(choices) != 1:
            raise ValueError(f"{net} 支线 {tap['pin']} 到 {tap['at']} 断开或额外分叉")
        i, q = choices[0]
        used.add(i)
        if abs(lines[i]["width"] - pair["widthMil"]) > WIDTH_TOL:
            raise ValueError(f"{net} 支线线宽与叠层不符")
        length += math.dist(*_ends(lines[i])) / MM
        points.append(q)
    if not used or length > tap["maxMm"]:
        raise ValueError(f"{net} 支线实测 {length:.4f} mm，核对端点及上限 {tap['maxMm']} mm")
    trunk = [line for i,line in enumerate(lines) if i not in used]
    if not _tap_clear(tap, points, pair["widthMil"], trunk):
        raise ValueError(f"{net} 支线在端点焊盘外再次接触主线")
    if not any(t["layer"] == layer and t["net"] == net and key(_point(host)) in map(key,_ends(t))
               for t in trunk):
        raise ValueError(f"{net} 支线接入点 {tap['at']} 缺主线")
    return trunk, points, length


def _stations(pair: dict, geometry: dict, *, tap_report=None):
    lines = geometry["lines"]
    if "terminalTap" in pair:
        lines, points, length = _read_tap(pair, lines)
        if tap_report is not None:
            tap = pair["terminalTap"]
            tap_report.update(pin=tap["pin"], at=tap["at"], lengthMm=round(length,4), maxMm=tap["maxMm"],
                              layer=tap["pad"]["layer"], points=points)
    sides = [pair["positive"], pair["negative"]]
    paths = [_path(n, p, lines, geometry["vias"], tuple(pair["references"])) for n, p in zip(sides, pair["pads"])]
    return paths, _via_stations(pair, paths)


def _via_stations(pair, paths):
    vias = [path[1] for path in paths]
    if len(vias[0]) != len(vias[1]):
        raise ValueError(f"{pair['name']} 两线换层次数不相同：{len(vias[0])}/{len(vias[1])}")
    stations = [(_point(a), _point(b)) for a, b in zip(*vias)]
    if any(not 0 < math.dist(a, b) <= RETURN_LIMIT for a, b in stations):
        raise ValueError(f"{pair['name']} 两线的同次换层点相距过远")
    return stations


def _parallel_lanes(pair, start, end, layer, obstacles):
    """同向焊盘列之间的差分走廊。中心线沿走向和 ±45° 搜索，铜线是该折线两侧的等距偏移。"""
    def unit(p,q):
        n = math.dist(p,q)
        if n == 0:
            raise ValueError(f"{pair['name']} 正负焊盘中心重合")
        return (q[0]-p[0])/n, (q[1]-p[1])/n
    def middle(p):
        return ((p[0][0]+p[1][0])/2,(p[0][1]+p[1][1])/2)
    def dot(a,b): return a[0]*b[0]+a[1]*b[1]
    a,b = middle(start),middle(end)
    normal = unit(start[1],start[0])
    forward = (normal[1],-normal[0])
    travel = (b[0]-a[0],b[1]-a[1])
    if dot(travel,forward)<0:
        forward = (-forward[0],-forward[1])
    nx = unit(end[1],end[0])
    alignment = dot(nx,normal)
    # 两端近似同排时，让整条走廊直达终端焊盘的有效铜面。中间必经焊盘保持原中心。
    # 最小边内切圆对旋转矩形、椭圆和长圆焊盘均成立；同时为完整线宽留空间。
    across = dot(travel, normal)
    if (pair.get("endsAtTerminal") and alignment > .99999 and abs(across) > .001 and
            all(side[-1].get("shape") in {"RECT","ROUND","ELLIPSE","OVAL","OBLONG"}
                and abs(across) + pair["widthMil"]/2 < min(side[-1]["w"],side[-1]["h"])/2
                for side in pair["pads"])):
        end = [(u-across*normal[0],v-across*normal[1]) for u,v in end]
        b = middle(end)
        travel = (b[0]-a[0], b[1]-a[1])
    orthogonal = abs(alignment)<0.00001
    if alignment < 0.99999 and not orthogonal:
        raise _PairObstacle("orientation", pair["endpoints"], f"{pair['name']} 两端正负焊盘次序或出线方向不同，需为转向或换层保留空间：{pair['endpoints']}")
    length,delta = dot(travel,forward),dot(travel,normal)
    pitch=pair["widthMil"]+pair["gapMil"]
    lead0,lead1=(abs(math.dist(*pp)-pitch)/2 for pp in (start,end))
    def straight_escape(row, center, direction, across_axis):
        # 数据脚之间的额外焊盘（如六脚 USB ESD 的 VBUS）要求两线先平行出脚，再向中间收拢。
        # 投影用实际板坐标的焊盘包围盒，同时覆盖旋转后的封装。
        half=math.dist(*row)/2
        escape=0.0
        for (x0,y0,x1,y1),net in obstacles.pads:
            if net in (pair["positive"],pair["negative"]): continue
            corners=[(x-center[0],y-center[1]) for x in (x0,x1) for y in (y0,y1)]
            along=[dot(c,direction) for c in corners]
            across=[dot(c,across_axis) for c in corners]
            # 细脚距封装需向外展开，两侧相邻的电源或信号脚也可能挡住扇出。
            # 把两线中心从实际脚距到目标节距的扫过范围投影到焊盘列上。
            clearance=TRACK_CLEAR+pair["widthMil"]/2
            bands=[sorted((sg*half,sg*pitch/2)) for sg in (-1,1)]
            near_launch=any(min(across)-clearance<high and max(across)+clearance>low for low,high in bands)
            between=min(across)<half and max(across)>-half
            if min(along)<=0<=max(along) and (near_launch or between):
                escape=max(escape,max(along)+TRACK_CLEAR+pair["widthMil"]/2+0.01)
                # 两线收拢前给中央地脚最近的孔留空间。孔心到 45° 斜段的法向距离
                # 为 (靠近一侧的横距 + 直出长度 - 孔心纵距) / √2。地孔仍逐个验障。
                if half > pitch/2 and (x0,y0,x1,y1) in pair.get("groundBoxes", ()):
                    side = half - abs((max(across)+min(across))/2)
                    radius = VIA_DIA/2
                    if side >= radius + clearance:
                        via_center = max(along) + VIA_CLEAR + radius
                        escape = max(escape, via_center + math.sqrt(2)*(radius+clearance) - side + .02)
        return escape
    # Express the arrival tangent in the departure frame, keeping P on the same side.
    arrival=(0.0,-math.copysign(1.0,dot(nx,forward))) if orthogonal else (1.0,0.0)
    arrival_world=(arrival[0]*forward[0]+arrival[1]*normal[0], arrival[0]*forward[1]+arrival[1]*normal[1])
    head=max(pair.get("launchClearanceMil",0.0), straight_escape(start,a,forward,normal))
    tail=straight_escape(end,b,(-arrival_world[0],-arrival_world[1]),nx)
    left=head+lead0
    right=length-arrival[0]*(tail+lead1)
    end_y=delta-arrival[1]*(tail+lead1)
    def world(x,y):
        return (round(a[0]+x*forward[0]+y*normal[0],3),round(a[1]+x*forward[1]+y*normal[1],3))
    def same(p,q): return math.dist(p,q)<0.01
    def build(spine):
        directions=[unit(p,q) for p,q in zip(spine,spine[1:])]
        result=[]
        for j,n in enumerate((pair["positive"],pair["negative"])):
            off=(1,-1)[j]*pitch/2
            body=[]
            for k,(x,y) in enumerate(spine):
                incoming = (1,0) if k==0 else directions[k-1]
                outgoing = arrival if k==len(spine)-1 else directions[k]
                scale=off/(1+dot(incoming,outgoing))
                turn = incoming[0]*outgoing[1]-incoming[1]*outgoing[0]
                if off*turn < -0.000001:
                    # 外侧绕内侧折点等距转向。直接连接两个斜接顶点会在折角形成更大的对内间距。
                    ix,iy=x+scale*(incoming[1]+outgoing[1]),y-scale*(incoming[0]+outgoing[0])
                    phi=math.atan2(incoming[1],incoming[0])
                    sweep=math.atan2(turn,dot(incoming,outgoing))
                    for jn in range(3):
                        theta=phi+sweep*jn/2
                        body.append(world(ix-2*off*math.sin(theta),iy+2*off*math.cos(theta)))
                else:
                    body.append(world(x-scale*(incoming[1]+outgoing[1]), y+scale*(incoming[0]+outgoing[0])))
            sign=(1,-1)[j]
            path=[start[j],world(head,sign*math.dist(*start)/2)]+body+[
                (end[j][0]-arrival_world[0]*tail,end[j][1]-arrival_world[1]*tail),end[j]]
            pts=[path[0]]
            for p in path[1:]:
                if not same(p,pts[-1]): pts.append(p)
            result.append({"net":n,"layer":layer,"points":pts,"width":pair["widthMil"],
                           "shape":"差分并行","from":pair["endpoints"][j][0],"to":pair["endpoints"][j][1],
                           "lengthMil":sum(math.dist(p,q) for p,q in zip(pts,pts[1:]))})
        return result
    clearance_run=right-left
    if clearance_run<=0.01:
        raise _PairObstacle("space", pair["endpoints"], f"{pair['name']} 两端焊盘扇出区重叠，前向空间 {length/MM:.2f} mm")
    peaks=sorted({0,delta,*[origin+s*pitch*k for origin in (0,delta) for s in (-1,1) for k in (2,4,8,16)]},
                 key=lambda y:(abs(y)+abs(delta-y),abs(y)))
    def candidates():
        if orthogonal:
            # A 90-degree change of heading uses two 45-degree bends with a straight diagonal.
            # When the landing faces the opposite way, provide a lateral approach between
            # two 45-degree transitions and check the whole swept pair against real obstacles.
            sgn=arrival[1]
            for excursion in [0,*[pitch*i for i in (2,4,8,12,16,24,32,48)]]:
                y=-sgn*excursion
                available=min(right-left-excursion,(end_y-y)*sgn)
                if available<=0: continue
                for fraction in (.5,.25,.75,.9,.125):
                    diagonal=available*fraction
                    for lead in (0.1,.4,.7):
                        first=left+(right-left-excursion-diagonal)*lead
                        yield [(left,0),(first,0),(first+excursion,y),(right-diagonal,y),
                               (right,y+sgn*diagonal),(right,end_y)]
            return
        for peak in peaks:
            up,down=abs(peak),abs(delta-peak)
            spare=clearance_run-up-down
            if spare<=0: continue
            for xfrac,yfrac in ((.25,.5),(.05,.9),(.05,.4),(.55,.4),(.4,.2)):
                x0=left+spare*xfrac
                x1=x0+up+spare*yfrac
                yield [(left,0),(x0,0),(x0+up,peak),(x1,peak),(x1+down,delta),(right,delta)]
        # 横向偏移可超过两端的前向空间。以两个 45° 折角转至横向，越过间隔后对称转回。
        direction=1 if delta>=0 else -1
        # 分别选择两段斜线的总跨度、入口直段和两段斜线的分界，窄通道可能只在一端留有空位。
        cuts=(.5,.25,.75,.125,.875,.375,.625,.0625,.9375,.1875,.8125,.3125,.6875,.4375,.5625)
        for fraction in sorted(cuts,reverse=True):
            diagonals=min(abs(delta),clearance_run)*fraction
            if diagonals<=0.01:continue
            for lead in cuts:
                x0=left+(clearance_run-diagonals)*lead
                for balance in cuts:
                    first=diagonals*balance
                    second=diagonals-first
                    x1=x0+first
                    yield [(left,0),(x0,0),(x1,direction*first),(x1,delta-direction*second),
                           (x1+second,delta),(right,delta)]
    first_hit=None
    for raw in candidates():
        spine=[raw[0]]
        for v in raw[1:]:
            if same(v,spine[-1]): continue
            if len(spine)>1 and dot(unit(spine[-2],spine[-1]),unit(spine[-1],v))>.999999:
                spine[-1]=v
            else: spine.append(v)
        # 内侧偏移线在折点切掉 d*tan(theta/2)。逐段用实际角度核算，避免短段回折，
        # 也避免把不足一个完整节距、却能合法容纳两个 45° 转角的走廊拒掉。
        dirs=[(1,0)]+[unit(p,q) for p,q in zip(spine,spine[1:])]+[arrival]
        cut=[pitch/2*abs(u[0]*v[1]-u[1]*v[0])/(1+dot(u,v)) for u,v in zip(dirs,dirs[1:])]
        if any(math.dist(p,q)<=cut[j]+cut[j+1]+0.01 for j,(p,q) in enumerate(zip(spine,spine[1:]))):
            continue
        paths=build(spine)
        bad=next((why for tr in paths if (why:=obstacles.clear(tr["net"],tr["points"],tr["width"],identify_pad=True))),None)
        if bad is None: return paths
        if first_hit is None: first_hit=bad
    why = first_hit if first_hit is not None else "没有足够的扇出和折角距离"
    raise _PairObstacle("corridor", pair["endpoints"], f"{pair['name']} 的同层差分走廊受阻：{why}；端点 {pair['endpoints']}", obstacle=why)


class _PairObstacle(ValueError):
    """保留真正受阻的那一段。多站或镜像短接时，整组首尾可能完全正常。"""

    def __init__(self, kind, pins, message, *, obstacle=None):
        super().__init__(message)
        self.kind = kind
        self.pins = pins
        self.obstacle = obstacle


class PairRoutingError(ValueError):
    """各对独立的规划结果，供命令行和离线候选比较共用。"""

    def __init__(self, failures):
        super().__init__("\n".join(f["message"] for f in failures))
        self.failures = failures


def _route_tap(pair, pads, board, lines, vias, slots):
    from .direct_route import shapes, _turn_exceeds_45
    tap = pair["terminalTap"]
    pad, host = tap["pad"], tap["host"]
    layer, net, width = pad["layer"], pad["net"], pair["widthMil"]
    lands = {r:dict(pads=[p for p in comp["pads"] if p["tht"] or p["layer"] == layer])
             for r,comp in pads.items()}
    occupied = [t for t in lines if t.get("layer",1) == layer]
    obs = Obstacles(lands,board,[],None,existing=occupied,existing_vias=vias,slots=slots)
    for _, points in shapes(_point(host),_point(pad)):
        length = sum(math.dist(a,b) for a,b in zip(points,points[1:]))
        if not 0 < length <= tap["maxMm"]*MM:
            continue
        if any(_turn_exceeds_45(*v) for v in zip(points,points[1:],points[2:])):
            continue
        if obs.clear(net,points,width) is None and _tap_clear(tap, points, width, occupied):
            return {"from":tap["at"], "to":tap["pin"], "net":net, "layer":layer, "points":points,
                    "width":width, "lengthMil":length, "shape":"端点支线", "pair":pair["name"]}
    raise _PairObstacle("tap", [[tap["at"], tap["pin"]]], f"{net} {tap['pin']} 到 {tap['at']} 缺同层短支线通道，上限 {tap['maxMm']} mm，核对位置与朝向")


def route_pairs(pairs, pads, board, existing, existing_vias, slots) -> tuple[list[dict], list[dict]]:
    """按声明次序预留各对走廊。一次列出所有未解通道，失败的局部铜不写入计划。"""
    tracks, vias, issues = [], [], []
    for pair in pairs:
        try:
            fresh, holes = _route_group(pair, pads, board, existing + track_segments(tracks),
                                        existing_vias + vias, slots)
            if "terminalTap" in pair:
                fresh.append(_route_tap(pair, pads, board, existing + track_segments(tracks+fresh),
                                        existing_vias + vias + holes, slots))
        except _PairObstacle as error:
            issues.append(dict(pair=pair["name"], kind=error.kind, pins=error.pins, message=str(error),
                               obstacle=error.obstacle))
            continue
        except ValueError as error:
            issues.append(dict(pair=pair["name"], kind="geometry", pins=pair["endpoints"], message=str(error)))
            continue
        tracks.extend(fresh)
        vias.extend(holes)
    if issues:
        raise PairRoutingError(issues)
    return tracks, vias


def _mirror_endpoints(ends):
    """只识别同一 USB-C 母座的标准 USB2 镜像触点；普通反序焊盘不作此解释。"""
    if len(ends) != 2 or min(map(len, ends)) < 2:
        return False
    names = [[pin.rsplit(".", 1) for pin in side[:2]] for side in ends]
    if len({ref for side in names for ref, _ in side}) != 1:
        return False
    rows = [tuple(pair[1] for pair in row) for row in zip(*names)]
    return set(rows) == {("A6", "A7"), ("B6", "B7")}


def _mirror_links(pair, board, pads, occupied, via_obs, slots):
    """在两极各自的焊盘端头外短接，然后从第二组触点成对出线。几何单位 mil。"""
    p, n = pair["positive"], pair["negative"]
    lands = pair["pads"]
    if any("layer" not in pad for side in lands for pad in side):
        raise ValueError(f"{pair['name']} 需要镜像触点的实际层号，请用同版 pcb_prepare 原生封装读回")
    layer = lands[0][0]["layer"]
    wanted = pair["terminalLayers"][0]
    layer_for = dict(zip(("top", "bottom"),pair["references"]))
    if wanted is not None and layer != layer_for[wanted]:
        raise ValueError(f"{pair['name']} 的指定起始层 {wanted} 与母座触点实际铜层 {layer} 不符")
    if any(pad["tht"] or pad["layer"] != layer for side in lands for pad in side):
        raise ValueError(f"{pair['name']} 的镜像短接需要同一外层上的四个独立贴片触点")
    width = pair["widthMil"]
    pads_on_layer = {r: {"pads": [v for v in comp["pads"] if v["tht"] or v.get("layer",1)==layer]}
                     for r, comp in pads.items()}
    def shape(net, pins, side, sign, extra):
        a, b = map(_point, side)
        dx, dy = b[0]-a[0], b[1]-a[1]
        length = math.hypot(dx, dy)
        if length < width or min(abs(dx), abs(dy)) > 0.2:
            return
        ux, uy = dx/length, dy/length
        # 固定在板坐标中的法向，两极的同号表示同侧，与各自引脚编号方向无关。
        nx, ny = ((0,sign) if abs(dx)>abs(dy) else (sign,0))
        boxes = [_pad_box(v) for row in lands for v in row]
        end = max((bb[2]-bb[0])*abs(nx)/2 + (bb[3]-bb[1])*abs(ny)/2 for bb in boxes)
        span = end + TRACK_CLEAR + width/2 + extra
        cut = min(length/3, span/3)
        def pt(base,h,z):
            return (round(base[0]+h*nx+z*ux,3), round(base[1]+h*ny+z*uy,3))
        points = [a, pt(a,span-cut,0), pt(a,span,cut), pt(b,span,-cut), pt(b,span-cut,0), b]
        ln = sum(map(math.dist, points, points[1:]))
        if ln/MM <= 3.5:
            return {"net":net,"layer":layer,"points":points,"width":width,"from":pins[0],"to":pins[1],
                    "shape":"USB-C 同极短接","lengthMil":ln}
    for sign in (-1, 1):
        for extra in (0.1, width/2, width):
            links = []
            for i, (net, flip) in enumerate(((p, sign), (n, -sign))):
                tr = shape(net, pair["endpoints"][i], lands[i], flip, extra)
                if tr is None:
                    break
                obs = Obstacles(pads_on_layer, board, [], None,
                                existing=[q for q in occupied if q.get("layer",1)==layer]+track_segments(links),
                                existing_vias=via_obs, slots=slots)
                if obs.clear(net,tr["points"],width,identify_pad=True):
                    break
                links.append(tr)
            if len(links)==2:
                yield links


def _mirror_exit_hint(bridge):
    """Explain an interleaved single-row connector whose requested pair departs inside both bridges."""
    contacts = [(bridge["endpoints"][i][j], _point(bridge["pads"][i][j]), i, j)
                for i in range(2) for j in range(2)]
    spread = [max(c[1][k] for c in contacts)-min(c[1][k] for c in contacts) for k in (0,1)]
    axis = int(spread[1] > spread[0])
    if spread[1-axis] > .2 or spread[axis] < 1:
        return ""
    ordered = sorted(contacts,key=lambda c:c[1][axis])
    if [c[3] for c in ordered] != [0,1,1,0] or any(a[2]==b[2] for a,b in zip(ordered,ordered[1:])):
        return ""
    return ("；实物单排焊盘依次为 " + "、".join(c[0] for c in ordered)
            + "，当前从中间两脚出线。可交换前两组路径站点，改由外侧两脚向板内引出，"
              "并让保护器和串阻的正负排布匹配新的出线次序，再复核两种插向。")


def _route_group(group, pads, board, existing, existing_vias, slots):
    if len(group["endpoints"][0])<3 or not _mirror_endpoints(group["endpoints"]):
        return _route_group_legs(group, pads, board, existing, existing_vias, slots)
    bridge = next(_legs(group))
    rest = {**group, "pads":[s[1:] for s in group["pads"]], "endpoints":[s[1:] for s in group["endpoints"]]}
    issues = []
    for links in _mirror_links(bridge, board, pads, existing, existing_vias, slots):
        # 从插座端头到四脚局部短接外才开始收拢。否则两条新线会切过相邻的同组触点。
        dx = abs(bridge["pads"][0][0]["x"]-bridge["pads"][0][1]["x"])
        dy = abs(bridge["pads"][0][0]["y"]-bridge["pads"][0][1]["y"])
        axis = 1 if dx>dy else 0
        span = max(abs(pt[axis]-tr["points"][0][axis]) for tr in links for pt in tr["points"])
        rest["launchClearanceMil"] = span + TRACK_CLEAR
        try:
            tracks, vias = _route_group_legs(rest,pads,board,existing+track_segments(links),existing_vias,slots)
        except ValueError as err:
            issues.append(err)
            continue
        return links+tracks, vias
    if issues:
        first = issues[0]
        detail = f"{group['name']} 镜像短接之后的出线走廊受阻：{first}" + _mirror_exit_hint(bridge)
        if isinstance(first, _PairObstacle):
            raise _PairObstacle(first.kind, first.pins, detail, obstacle=first.obstacle) from first
        raise ValueError(detail) from first
    raise ValueError(f"{group['name']} 在连接器两侧均找不到满足 3.5 mm 和铜间距的同极短接线：{bridge['endpoints']}")


def _perimeter_approach(pair, pads):
    """失败后从实物焊盘中心求外侧排的支撑线，报告另一站落在排的哪侧。"""
    findings = []
    for station in (0, 1):
        names = [side[station] for side in pair["endpoints"]]
        ref = names[0].rsplit(".", 1)[0]
        if names[1].rsplit(".", 1)[0] != ref:
            continue
        row = [_point(side[station]) for side in pair["pads"]]
        peer = [_point(side[1-station]) for side in pair["pads"]]
        pitch = math.dist(*row)
        if pitch == 0:
            continue
        nx, ny = (row[0][1]-row[1][1])/pitch, (row[1][0]-row[0][0])/pitch
        def depth(p):
            return (p[0]-row[0][0])*nx + (p[1]-row[0][1])*ny
        distances = [depth(_point(p)) for p in pads[ref]["pads"]]
        tol = .2  # mil，原生坐标量化
        if sum(abs(d) <= tol for d in distances) < 3:
            continue
        if min(distances) >= -tol and max(distances) > tol:
            inward = 1
        elif max(distances) <= tol and min(distances) < -tol:
            inward = -1
        else:
            continue
        offsets = [inward*depth(p) for p in peer]
        if min(offsets) > tol:
            others = "、".join(side[1-station] for side in pair["endpoints"])
            depths = [f"{d/MM:.2f}" for d in sorted(offsets)]
            projection = "、".join(dict.fromkeys(depths))
            findings.append(f"{'、'.join(names)} 位于 {ref} 的外围引脚排；{others} 两脚均在该排的封装内侧方向"
                            f"（垂直投影 {projection} mm）。"
                            "核对引脚实际出线方向和插口朝向，再选相邻站的方向与通道。")
    return " ".join(findings)


def _route_group_legs(group, pads, board, existing, existing_vias, slots):
    tracks, vias = [], []
    for pair in _legs(group):
        layers = list(pair["references"])
        layer_for = {"top": layers[0], "bottom": layers[1]}
        allowed = []
        for terminals, requested in zip(zip(*pair["pads"]), pair["terminalLayers"]):
            choices = [ly for ly in layers if all(p["tht"] or p.get("layer", 1) == ly for p in terminals)]
            if requested is not None:
                choices = [ly for ly in choices if ly == layer_for[requested]]
            if not choices:
                raise ValueError(f"{pair['name']} 的两端焊盘需成对位于已建模的外层")
            allowed.append(choices)
        start_layer, end_layer = min(product(*allowed), key=lambda pair: pair[0] != pair[1])

        start_pads, end_pads = [list(map(_point, terminals)) for terminals in zip(*pair["pads"])]
        if start_layer == end_layer:
            layer = start_layer
            layer_pads = {ref: {"pads": [p for p in part["pads"] if p["tht"] or p.get("layer",1)==layer]}
                          for ref, part in pads.items()}
            occupied = [t for t in existing if t.get("layer",1)==layer] + track_segments(tracks, layer)
            obs = Obstacles(layer_pads, board, [], None, existing=occupied, existing_vias=existing_vias+vias, slots=slots)
            try:
                lanes = _parallel_lanes(pair, start_pads, end_pads, layer, obs)
            except ValueError as error:
                # 同一对可能跨多个保护器。只报告受阻段，按规格正负极的顺序打印实盘坐标。
                rows = []
                for names, lands in zip(zip(*pair["endpoints"]), zip(*pair["pads"])):
                    rows.append(" → ".join(f"{name}({pad['x']/MM:.2f},{pad['y']/MM:.2f})"
                                           for name, pad in zip(names, lands)))
                finding = _perimeter_approach(pair, layer_pads)
                detail = f"{error}。板上 P→N 焊盘中心 mm，{' / '.join(rows)}"
                if finding:
                    detail += f"。{finding}"
                if isinstance(error, _PairObstacle):
                    raise _PairObstacle(error.kind, error.pins, detail, obstacle=error.obstacle) from error
                raise ValueError(detail) from error
            tracks.extend(lanes)
            continue
        center = lambda pp: ((pp[0][0]+pp[1][0])/2, (pp[0][1]+pp[1][1])/2)
        a, b = center(start_pads), center(end_pads)
        length = math.dist(a,b)
        if length <= 0:
            raise ValueError(f"{pair['name']} 的两组焊盘中心重合")
        ux, uy = (b[0]-a[0])/length, (b[1]-a[1])/length
        nx, ny = -uy, ux

        def offset(p, c):
            return (p[0]-c[0])*nx + (p[1]-c[1])*ny

        if any(abs((p[0]-c[0])*ux + (p[1]-c[1])*uy) > 0.5
               for pp,c in ((start_pads,a),(end_pads,b)) for p in pp) or offset(start_pads[0],a)*offset(end_pads[0],b) <= 0:
            raise _PairObstacle("orientation", pair["endpoints"], f"{pair['name']} 需要对向、同序的差分焊盘，请调整接口朝向和排布")

        pitch = pair["widthMil"] + pair["gapMil"]
        via_pitch = max(pitch, 1.0*MM, VIA_DIA+DRC_BASE)
        crosses = start_layer != end_layer
        via_fan = (via_pitch-pitch)/2
        leads = [abs(abs(offset(pp[0], c))-pitch/2) for pp,c in ((start_pads,a),(end_pads,b))]
        if length <= sum(leads) or (
            crosses and length/2 <= max(leads)+via_fan):
            raise _PairObstacle("space", pair["endpoints"], f"{pair['name']} 两端间距不足以完成差分扇出")

        def xy(x,y):
            return round(a[0]+x*ux+y*nx,3), round(a[1]+x*uy+y*ny,3)

        pair_tracks, pair_vias = [], []
        for index,n in enumerate((pair["positive"],pair["negative"])):
            sign = math.copysign(1,offset(start_pads[index],a))
            y = sign*pitch/2
            start = [start_pads[index], xy(leads[0],y)]
            end = [xy(length-leads[1],y), end_pads[index]]
            groups = [(start_layer,start+end)]
            if crosses:
                m = length/2
                v = xy(m,sign*via_pitch/2)
                groups = [(start_layer,start+[xy(m-via_fan,y),v]), (end_layer,[v,xy(m+via_fan,y)]+end)]
                pair_vias.append({"net":n,"x":v[0],"y":v[1],"d":VIA_DIA})
            for ly, points in groups:
                clean = [points[0]] + [p for i,p in enumerate(points[1:]) if math.dist(p,points[i]) > 0.01]
                pair_tracks.append({"net":n,"layer":ly,"points":clean,"width":pair["widthMil"],
                                    "shape":"差分并行","from":pair["endpoints"][index][0],
                                    "to":pair["endpoints"][index][1],
                                    "lengthMil":sum(math.dist(x,y) for x,y in zip(clean,clean[1:]))})

        for layer in layers:
            layer_pads = {r: {"pads":[p for p in v["pads"] if p["tht"] or p.get("layer",1)==layer]} for r,v in pads.items()}
            old = [t for t in existing if t.get("layer",1)==layer] + track_segments(tracks, layer)
            obs = Obstacles(layer_pads, board, [], None, existing=old, existing_vias=existing_vias+vias, slots=slots)
            for t in pair_tracks:
                if t["layer"] == layer:
                    blocked = obs.clear(t["net"], t["points"], t["width"],identify_pad=True)
                    if blocked:
                        raise ValueError(f"{pair['name']} 的差分走线通道受阻：{blocked}")
        tracks.extend(pair_tracks)
        vias.extend(pair_vias)
    return tracks, vias


def track_segments(tracks: list[dict], layer: int | None = None) -> list[dict]:
    return [{"x0":a[0],"y0":a[1],"x1":b[0],"y1":b[1],"layer":t["layer"],"width":t["width"],"net":t["net"]}
            for t in tracks if layer is None or t["layer"] == layer for a,b in zip(t["points"],t["points"][1:])]


def _return_pair(a, b, candidates):
    mid = ((a[0]+b[0])/2, (a[1]+b[1])/2)

    def outward(p, end, other):
        return (p[0]-end[0])*(end[0]-other[0]) + (p[1]-end[1])*(end[1]-other[1]) > 0

    side_a = [p for p in candidates if math.dist(a, p) <= RETURN_LIMIT and outward(p, a, b)]
    side_b = [p for p in candidates if math.dist(b, p) <= RETURN_LIMIT and outward(p, b, a)]
    return next(((p, q) for p, q in product(side_a, side_b)
                 if math.dist((2*mid[0]-p[0], 2*mid[1]-p[1]), q) <= MIRROR_TOL), None)


def plan_return_vias(pairs, geometry: dict, ground: str, pads: dict, board: tuple, slots: list) -> list[dict]:
    if not pairs:
        return []
    copper = Copper(pads, geometry["lines"], geometry["vias"], _hulls(pads), slots)
    existing = [_point(v) for v in geometry["vias"] if v["net"] == ground and v["type"] == 0]
    result = []
    for pair in pairs:
        # 路径结构错误由验收报告逐对列出，结构无效的走线没有可用的换层站点。
        try:
            _, stations = _stations(pair, geometry)
        except ValueError:
            continue
        for a, b in stations:
            if _return_pair(a, b, existing):
                continue
            d = math.dist(a, b)
            ux, uy = (a[0]-b[0])/d, (a[1]-b[1])/d
            for offset in (1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0):
                p = (a[0]+ux*offset*MM, a[1]+uy*offset*MM)
                q = (b[0]-ux*offset*MM, b[1]-uy*offset*MM)
                if all(EDGE_IN <= x <= board[0]-EDGE_IN and EDGE_IN <= y <= board[1]-EDGE_IN
                       and copper.ok((x,y), ground) for x,y in (p,q)):
                    for x,y in (p,q):
                        xy = (round(x,2), round(y,2))
                        result.append({"x": xy[0], "y": xy[1]})
                        copper.add_via(xy, ground)
                        existing.append(xy)
                    break
    return result


def measure_stack(physical, copper_ids, target_layers):
    """Keep actual and requested dimensions separate, including the two outside dielectrics."""
    units = {"mil":0.0254, "mm":1.0}
    unit = physical.get("unit")
    layers = [p for p in physical["layers"] if p["kind"] in ("copper","dielectric")]
    copper = [p["layerId"] for p in layers if p["kind"]=="copper"]
    pattern = ["copper" if "铜" in name else "dielectric" for name,_ in target_layers]
    ordered = copper == copper_ids and [p["kind"] for p in layers] == pattern
    rows=[]
    for i,(name,target) in enumerate(target_layers):
        value = layers[i].get("thickness") if ordered else None
        actual = round(value*units[unit],5) if unit in units and type(value) in (int,float) and math.isfinite(value) and value>0 else None
        rows.append({"layer":name,"targetMm":target,"editorMm":actual,
                     "matches":abs(actual-target)<=.003 if actual is not None else None})
    complete = all(row["editorMm"] is not None for row in rows)
    return {"editorPhysicalCopper":copper,"editorPhysicalStackupComplete":complete,
            "editorThicknessMatches":all(row["matches"] for row in rows) if complete else None,
            "thicknessComparison":rows}


def check_board(spec, pcb: dict) -> dict:
    stack = routing_stack(spec.copper_layers, spec.stackup_name)
    ground = reference_ground(spec)
    pairs = plan_pairs(spec, pcb["pads"], stack, ground)
    fab_stack = profile(spec.copper_layers)["stackups"][spec.stackup_name]
    result = check_pairs(pairs, pcb, ground, fab_stack["thicknessMm"])
    problems, warnings = [], []
    if set(pcb["copper"]) != set(stack["copper"]):
        problems.append("PCB 启用的铜层与板厂叠层不一致")
    measured = measure_stack(pcb["physicalStackup"],stack["copper"],fab_stack["layers"])
    if measured["editorThicknessMatches"] is False:
        diff = [f"{row['layer']} {row['editorMm']:g}/{row['targetMm']:g}" for row in measured["thicknessComparison"] if not row["matches"]]
        warnings.append(f"编辑器/订板目标厚度不同（mm）：{', '.join(diff)}。下单需指定 {spec.stackup_name}，阻抗尚未实测")
    elif measured["editorThicknessMatches"] is None:
        warnings.append(f"编辑器物理层厚、顺序或单位未完整读回，下单时按 {spec.stackup_name} 确认叠层")
    result.update(ok=all(not row["problems"] for row in result["pairs"]) and not problems,problems=problems,warnings=warnings,stackup=spec.stackup_name,
                  layers=stack["copper"],thicknessMm=fab_stack["thicknessMm"],**measured)
    return result


def check_pairs(pairs, geometry: dict, ground: str, thickness_mm: float) -> dict:
    from .physical_zones import pour_paths
    fills = defaultdict(list)
    for row in geometry["fills"]:
        if row.get("fill") is False:
            continue  # 热焊盘辐条不能作为连续参考地
        rings = pour_paths(row["polygon"])
        if rings:
            fills[row["layer"], row["net"]].append(rings)

    bounds = {}
    for pieces in fills.values():
        for shape in pieces:
            for ring in shape:
                xs,ys = zip(*ring)
                bounds[id(ring)] = (min(xs),min(ys),max(xs),max(ys))

    def contains(ring, p):
        x,y = p
        x0,y0,x1,y1 = bounds[id(ring)]
        return x0 <= x <= x1 and y0 <= y <= y1 and _inside(p, ring)

    def solid(layer, net, p):
        return any(contains(shape[0],p) and not any(contains(h,p) for h in shape[1:])
                   for shape in fills[layer, net])

    def reference_void(layer, point):
        for shape in fills[layer, ground]:
            if contains(shape[0], point):
                for hole in shape[1:]:
                    if contains(hole, point):
                        return hole
        return None

    def launch_apertures(terminals, layer):
        """允许含端点焊盘、轮廓完整落在同一组焊盘邻域内的制造避空。"""
        plated = [p for p in terminals if p["tht"]]
        result = []
        for shape in fills[layer, ground]:
            for hole in shape[1:]:
                boxes = [_pad_box(p) for p in plated if _inside(_point(p), hole)]
                if not boxes:
                    continue
                x0 = min(b[0] for b in boxes) - PAD_ANTIPAD_MARGIN
                y0 = min(b[1] for b in boxes) - PAD_ANTIPAD_MARGIN
                x1 = max(b[2] for b in boxes) + PAD_ANTIPAD_MARGIN
                y1 = max(b[3] for b in boxes) + PAD_ANTIPAD_MARGIN
                if all(x0 <= x <= x1 and y0 <= y <= y1 for x,y in hole):
                    result.append(hole)
        return result

    def check(pair, measured_paths=None):
        problems = []
        out = {"name": pair["name"], "endpoints":pair["endpoints"], "targetOhm": pair["targetOhm"], "widthMil": pair["widthMil"],
               "gapMil": pair["gapMil"], "maxSkewMm": pair["maxSkewMm"], "problems": problems}
        if set(geometry["arcNets"]) & {pair["positive"], pair["negative"]}:
            problems.append("差分走线存在未纳入几何测量的圆弧")
            return out
        try:
            if measured_paths is None:
                detail = {}
                paths, stations = _stations(pair, geometry, tap_report=detail)
                if detail:
                    out["terminalTap"] = detail
                    ref = pair["references"][detail["layer"]]
                    pts = detail["points"]
                    for a, b in zip(pts, pts[1:]):
                        samples = max(1, math.ceil(math.dist(a,b)/SAMPLE))
                        if any(not solid(ref, ground, (a[0]+(b[0]-a[0])*i/samples, a[1]+(b[1]-a[1])*i/samples))
                               for i in range(samples+1)):
                            problems.append(f"{detail['pin']} 端点支线参考地不连续")
                            break
            else:
                paths, stations = measured_paths, _via_stations(pair, measured_paths)
        except ValueError as exc:
            problems.append(str(exc))
            return out
        refs = pair["references"]
        if any(t["layer"] not in refs for tracks, _ in paths for t in tracks):
            problems.append("走线占用了未给出阻抗截面的层")
            return out
        lengths = [sum(math.dist(*_ends(t)) for t in tracks)/MM + len(vs)*thickness_mm for tracks, vs in paths]
        out["lengthsMm"] = [round(v, 4) for v in lengths]
        out["skewMm"] = round(abs(lengths[0]-lengths[1]), 4)
        if abs(lengths[0]-lengths[1]) > pair["maxSkewMm"]:
            problems.append(f'对内长度差 {out["skewMm"]} mm 超过规格')
        out["viaCounts"] = [len(vs) for _, vs in paths]
        out["widthsMil"] = sorted({round(t["width"], 3) for tracks, _ in paths for t in tracks})
        if any(abs(w - pair["widthMil"]) > WIDTH_TOL for w in out["widthsMil"]):
            problems.append(f'线宽读回 {out["widthsMil"]} mil 与叠层参数不一致')

        apertures = {ref: [hole for terminals in zip(*pair["pads"]) for hole in launch_apertures(terminals, ref)]
                     for ref in refs.values()}
        gaps, reference_misses, missing_peer, nearby = [], [], 0, 0
        voids = {}
        gap_worst = None
        pour_samples = {}
        for index, (tracks, vias) in enumerate(paths):
            peer = paths[1-index][0]
            pads = pair["pads"][index]
            for t in tracks:
                a, b = _ends(t)
                length = math.dist(a, b)
                if not length:
                    continue
                count = math.ceil(length / SAMPLE)
                normal = (a[1]-b[1])/length, (b[0]-a[0])/length
                layer = t["layer"]
                other = [q for q in peer if q["layer"] == layer]
                side_nets = [n for ly,n in fills if ly == layer]
                for i in range(count):
                    f = (i+0.5)/count
                    p = (a[0]+f*(b[0]-a[0]), a[1]+f*(b[1]-a[1]))
                    near_via = any(math.dist(p, _point(v)) <= VIA_ESCAPE for v in vias)
                    near_pad = any(math.dist(p, _point(pad)) <= PAD_ESCAPE for pad in pads)
                    edges = [(p[0]+sign*normal[0]*t["width"]/2, p[1]+sign*normal[1]*t["width"]/2) for sign in (-1,1)]
                    ref = refs[layer]
                    if near_via:
                        continue
                    missing = [q for q in (p,*edges) if not solid(ref,ground,q)
                               and not any(_inside(q,hole) for hole in apertures[ref])]
                    if missing:
                        reference_misses.append({"net": t["net"], "layer": ref, "xyMm": [round(v/MM, 3) for v in p]})
                        # 只关联同一真实避空轮廓里的异网孔。边界缺口不能归给碰巧靠近的孔。
                        hole = reference_void(ref, missing[0])
                        key = (ref,t["net"],id(hole))
                        if key not in voids:
                            nearby_vias = [] if hole is None else [
                                dict(net=v["net"], xyMm=[round(x/MM,3) for x in _point(v)])
                                for v in geometry["vias"] if v["net"] != ground and contains(hole, _point(v))]
                            voids[key] = dict(layer=ref, net=t["net"], samples=0, centerSamples=0,
                                              firstXyMm=[round(x/MM,3) for x in missing[0]],
                                              viasInVoid=nearby_vias)
                        voids[key]["samples"] += 1
                        if p in missing:
                            voids[key]["centerSamples"] += 1
                    if near_pad:
                        continue
                    if other:
                        gap = min(_pt_seg(p, *_ends(q))-(t["width"]+q["width"])/2 for q in other)
                        gaps.append(gap)
                        error = abs(gap-pair["gapMil"])
                        if error > GAP_TOL and (gap_worst is None or error > gap_worst[0]):
                            gap_worst = (error, {"net":t["net"], "layer":layer, "xyMm":[round(v/MM,3) for v in p], "gapMil":round(gap,3)})
                    else:
                        missing_peer += 1
                    sample_hit = False
                    for n in side_nets:
                        for d,sign in product(range(2,int(COPLANAR_CLEAR)+1,2),(-1,1)):
                            pos = (p[0]+sign*normal[0]*(t["width"]/2+d), p[1]+sign*normal[1]*(t["width"]/2+d))
                            if solid(layer,n,pos):
                                row = pour_samples.setdefault((layer,n), {"layer":layer, "pourNet":n,
                                     "signalNet":t["net"], "trackXyMm":[round(v/MM,3) for v in p],
                                     "sampleXyMm":[round(v/MM,3) for v in pos], "samples":0})
                                row["samples"] += 1
                                sample_hit = True
                                break
                    nearby += int(sample_hit)
        if gap_worst is not None:
            out["worstGapAt"] = gap_worst[1]
        if pour_samples:
            out["coplanarPours"] = list(pour_samples.values())
        out["referenceMisses"] = len(reference_misses)
        if reference_misses:
            out["referenceMissAt"] = reference_misses[:8]
            out["referenceVoids"] = list(voids.values())
        out["gapRangeMil"] = [round(min(gaps), 3), round(max(gaps), 3)] if gaps else []
        if reference_misses:
            problems.append(f"{len(reference_misses)} 处采样缺少连续参考地")
        if missing_peer:
            problems.append(f"{missing_peer} 处采样缺少同层伴线")
        if not gaps or any(abs(g-pair["gapMil"]) > GAP_TOL for g in gaps):
            problems.append(f'线距读回 {out["gapRangeMil"]} mil 与叠层参数不一致，或有效并行段不足')
        if nearby:
            owners = "、".join(f"{row['pourNet']}@L{row['layer']} {row['sampleXyMm']} mm" for row in pour_samples.values())
            problems.append(f"{nearby} 处有邻近的同层覆铜，改变了非共面微带截面：{owners}")

        out["transitions"] = []
        if not stations:
            return out
        candidates = []
        for v in geometry["vias"]:
            if v["net"] != ground or v["type"] != 0:
                continue
            x,y = _point(v)
            r = v["d"]*0.4
            ring = [(x+r*math.cos(i*math.pi/4),y+r*math.sin(i*math.pi/4)) for i in range(8)]
            if all(any(solid(ref, ground, p) for p in ring) for ref in refs.values()):
                candidates.append((x,y))
        for a,b in stations:
            hit = _return_pair(a,b,candidates)
            distances = [round(math.dist(p,q)/MM,3) for p,q in zip((a,b),hit)] if hit else []
            out["transitions"].append({"signalMm": [[round(v/MM,3) for v in p] for p in (a,b)],
                                       "groundDistanceMm": distances})
            if not hit:
                problems.append(f"换层点 {out['transitions'][-1]['signalMm']} 附近缺少跨接两参考面的对称地孔")
        return out

    def check_receptacle(pair):
        # A USB-C launch can be a tree. Check the active path of each plug orientation
        # separately, then require both paths together to account for all external copper and vias.
        ref = pair["endpoints"][0][0].rsplit(".",1)[0]
        out = {k:pair[k] for k in ("name","endpoints","targetOhm","widthMil","gapMil","maxSkewMm")}
        problems = out["problems"] = []
        try:
            from ..skills.easyboard.scripts.trace_span import receptacle_paths
        except ModuleNotFoundError as error:
            if error.name != "shapely":
                raise
            problems.append("USB-C 两个插向尚未测量，请安装 EasyBoard 的 cam 依赖")
            return out
        try:
            read = receptacle_paths(geometry,ref,*(side[-1] for side in pair["endpoints"]),geometry=True)
        except (ValueError,KeyError) as error:
            problems.append(f"未能核对 USB-C 两个插向的实际铜线：{error}")
            return out
        out["usbReceptacle"] = read
        problems.extend(read["measurementErrors"])
        faces = {}
        for side,ends in zip(("DP","DM"),pair["endpoints"]):
            spans = read["spans"][side]
            bridge = spans["bridge"]
            if "error" not in bridge:
                length = bridge["landEdgeToEdgeMm"] + bridge["throughViasOnPath"]*thickness_mm
                if length > 3.5:
                    problems.append(f"{ref} {side} 镜像触点短接铜长约 {length:.3f} mm，超过 3.5 mm")
            copper, via_ids = {}, set()
            seen = []
            for face in ("A","B"):
                span = spans[face]
                if "error" in span:
                    continue
                geo = span.pop("geometry")
                seen.append(geo)
                faces.setdefault(face,[]).append((geo["tracks"],geo["vias"]))
                for track in geo["tracks"]:
                    p,q = sorted(_ends(track))
                    copper[(track["layer"],p,q)] = math.dist(p,q)
                via_ids.update(geo["viaIndices"])
                stops = [pin for pin in geo["padOrder"] if pin in ends[2:]]
                if stops != ends[2:]:
                    problems.append(f"{face} 面 {side} 路径应顺次经过 {ends[2:]}，实际 {stops}，各支线 mm {span['padBranchMm']}")
            if len(seen)==2:
                extra = seen[0]["totalCenterlineMil"]-sum(copper.values())
                # Graph nodes are rounded to five decimal places in mil.
                if abs(extra) > .00003*(1+len(copper)) or len(via_ids)!=seen[0]["totalVias"]:
                    problems.append(f"{side} 两个插向之外仍有 {extra/MM:.4f} mm 铜线或未归入通路的过孔")
            for i,terminal in enumerate(pair["pads"][0 if side=="DP" else 1][2:-1],2):
                # Preserve the through-pad centre criterion for every declared intermediate device.
                if not any(t["net"]==terminal["net"] and (terminal["tht"] or t["layer"]==terminal["layer"])
                           and _pt_seg(_point(terminal),*_ends(t))<=.15 for t in geometry["lines"]):
                    problems.append(f"{ends[i]} 的中心未被实际走线经过")
        by_face = out["orientations"] = {}
        for face,paths in faces.items():
            if len(paths)!=2:
                continue
            idx = next(i for i,pin in enumerate(pair["endpoints"][0][:2]) if pin.endswith("."+face+"6"))
            active = {**pair,"pads":[[s[idx],*s[2:]] for s in pair["pads"]],
                      "endpoints":[[s[idx],*s[2:]] for s in pair["endpoints"]]}
            result = check(active,paths)
            by_face[face] = result
            problems.extend(f"{ref} {face} 面：{issue}" for issue in result["problems"])
        raw_widths = {t["width"] for t in geometry["lines"] if t["net"] in (pair["positive"],pair["negative"])}
        if any(abs(w-pair["widthMil"])>WIDTH_TOL for w in raw_widths):
            problems.append(f"镜像触点及主线读回线宽 {sorted(raw_widths)} mil 与叠层参数不一致")
        return out

    reports = [check_receptacle(p) if len(p["endpoints"][0])>=3 and _mirror_endpoints(p["endpoints"])
               else check(p) for p in pairs]
    return {"ok": all(not p["problems"] for p in reports), "pairs": reports}
