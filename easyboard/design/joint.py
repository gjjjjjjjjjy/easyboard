"""Joint selection of poses, fanouts and complete routing alternatives on a fixed native PCB.

Absolute editor coordinates and lengths in mil. Angles below are physical CCW deltas.
Input copper is retained. Only explicitly named, unlocked and unconnected parts can move.
Uses EasyBoard's optional SI dependencies. No editor writes.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import pairwise, product
import math

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix
from shapely import LineString, Point, STRtree, affinity

from easyboard.skills.easyboard.scripts.trace_span import land
from .route_shape import trace_review


@dataclass(frozen=True)
class Feature:
    kind: str
    layer: int                    # 0 = through all layers
    net: str
    geometry: object
    radius: float
    owner: str


def _line(t):
    return Feature("track", t["layer"], t["net"],
                   LineString([(t["x0"], t["y0"]), (t["x1"], t["y1"])]), t["width"]/2, t["net"])


def _via(v):
    if v["type"] != 0:
        raise ValueError("Expected through vias")
    return Feature("via", 0, v["net"], Point(v["x"], v["y"]), v["d"]/2, v["net"])


def _segments(net, layer, width, points):
    return [dict(net=net, layer=layer, width=width, x0=x, y0=y, x1=u, y1=v)
            for (x,y),(u,v) in pairwise(points) if (x,y) != (u,v)]


def _doglegs(a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    diagonal = min(abs(dx),abs(dy))
    if diagonal == 0 or abs(dx) == abs(dy):
        yield a, b
        return
    x, y = math.copysign(diagonal,dx), math.copysign(diagonal,dy)
    yield a, (a[0]+x,a[1]+y), b
    yield a, (b[0]-x,b[1]-y), b


class JointPlan:
    """Supply a board polygon with cutouts, native clearance values and optional reference copper.

    spacing maps sorted kind pairs ('pad', 'track', 'via') to clearance. A rule callback
    can refine it by net. via_pitch is minimum centre distance between drilled vias.
    bodies maps refs to (layer, absolute courtyard polygon), poses to lists of (x,y,turn).
    Pose zero is the original position and is included automatically.
    """
    def __init__(self, pcb, boundary, *, spacing, edge, via_pitch, poses, bodies,
                 body_gap, keepouts=(), references=None, clearance=None, antipad=None):
        self.pcb = pcb
        self.priority = set()
        self.boundary = boundary
        self.edge = edge
        self.spacing = spacing
        self.via_pitch = via_pitch
        self.body_gap = body_gap
        self.rule = clearance
        self.references = references
        self.antipad = antipad  # Via land edge to edge of the clearance in the adjacent reference.
        self.fixed = list(keepouts)
        self.fixed += [_line(t) for t in pcb["lines"]]
        self.fixed += [_via(v) for v in pcb["vias"]]
        self.poses = {}
        self.pin_refs = defaultdict(set)
        self.choices = []
        self.groups = defaultdict(list)
        self.pose_id = {}
        self.rejected = defaultdict(Counter)
        self.matches = []
        if not boundary.is_valid or boundary.is_empty:
            raise ValueError("Invalid board polygon")
        if not set(bodies).issubset(pcb["pads"]):
            raise ValueError("Unknown courtyard ref")
        if set(poses) - set(pcb["pads"]):
            raise ValueError("Unknown movable ref")
        if antipad is not None and antipad < 0:
            raise ValueError("Negative anti-pad clearance")
        if min(edge, via_pitch, body_gap, *spacing.values()) < 0:
            raise ValueError("Negative spacing")
        for ref, part in pcb["pads"].items():
            for pad in part["pads"]:
                self.pin_refs[pad["net"]].add(ref)
            options = [(part["x"],part["y"],0)]
            if ref in poses:
                if part["locked"] is not False:
                    raise ValueError(f"Locked part {ref}")
                if ref not in bodies:
                    raise ValueError(f"Missing courtyard for {ref}")
                options.extend(poses[ref])
            for idx, (x,y,turn) in enumerate(dict.fromkeys(map(tuple, options))):
                centre = (part["x"],part["y"])
                dx,dy = x-centre[0],y-centre[1]
                def transform(shape):
                    return affinity.translate(affinity.rotate(shape,turn,origin=centre),dx,dy)
                rows = []
                pins = []
                for pad in part["pads"]:
                    layer = 0 if pad["tht"] else pad["layer"]
                    shape = transform(land(pad))
                    rows.append(Feature("pad", layer, pad["net"], shape, 0, ref))
                    xy = transform(Point(pad["x"],pad["y"]))
                    pins.append(dict(pad, x=xy.x, y=xy.y, rot=pad["rot"]+turn))
                if ref in bodies:
                    layer,shape = bodies[ref]
                    rows.append(Feature("body",layer,"",transform(shape),0,ref))
                self.poses[ref,idx] = pins
                if ref in poses:
                    change = dict(ref=ref, x=x, y=y, turn=turn, index=idx)
                    self.pose_id[ref,idx] = len(self.choices)
                    self._store(("pose",ref), rows, change, {}, math.hypot(dx,dy) + abs(turn)/90, {})
                else:
                    self.fixed.extend(rows)
        for ref in poses:
            for a in self.choices[self.pose_id[ref,0]]["features"]:
                if a.kind == "pad" and any(b.net==a.net and b.kind in ("track","via")
                        and (a.layer in (0,b.layer) or b.layer == 0) and a.geometry.distance(b.geometry)<=b.radius
                        for b in self.fixed):
                    raise ValueError(f"{ref} contacts retained copper. Include affected routes in the trial.")
        self.index = STRtree([p.geometry for p in self.fixed])
        self.margin = max(body_gap, via_pitch, *spacing.values()) + max((p.radius for p in self.fixed), default=0)
        self.forbidden = set()
        for i,option in enumerate(self.choices):
            if self._blocked(option["features"], option["group"]):
                self.forbidden.add(i)

    def _store(self, group, features, value, requires, cost, spans):
        self.groups[group].append(len(self.choices))
        self.choices.append(dict(group=group, features=features, value=value, requires=requires,
                                 cost=cost, spans=spans))

    def _conflict(self, a, b):
        if a.layer and b.layer and a.layer != b.layer:
            return False
        kinds = {a.kind,b.kind}
        if "reference" in kinds:
            if "via" not in kinds or a.net == b.net:
                return False
            distance = a.radius + b.radius
        elif "body" in kinds:
            if kinds != {"body"}:
                return False
            distance = self.body_gap
        elif "keepout" in kinds:
            distance = a.radius + b.radius
        else:
            same = a.net and a.net == b.net
            if same and "track" in kinds:
                return False
            gap = self.spacing[tuple(sorted((a.kind,b.kind)))]
            if self.rule is not None:
                gap = self.rule(a,b)
                if not 0 <= gap <= max(self.spacing.values()):
                    raise ValueError("Rule clearance outside supplied spatial search bounds")
            distance = a.radius + b.radius + gap
            if kinds == {"via"}:
                distance = max(self.via_pitch, distance)
        actual = a.geometry.distance(b.geometry)
        return actual < distance - 1e-7 or actual == 0

    def _blocked(self, features, group):
        for a in features:
            if not self.boundary.covers(a.geometry) or (a.kind != "body" and
                    self.boundary.boundary.distance(a.geometry) < self.edge+a.radius-1e-7):
                self.rejected[group]["board edge"] += 1
                return True
            for j in self.index.query(a.geometry, predicate="dwithin", distance=self.margin+a.radius):
                b = self.fixed[j]
                if self._conflict(a,b):
                    self.rejected[group][b.owner] += 1
                    return True
        return False

    def pin(self, key, idx=0):
        ref, num = key.rsplit(".",1)
        p, = [p for p in self.poses[ref,idx] if str(p["num"]) == num]
        return p

    def _review(self, lines, vias, poses):
        refs = {ref for line in lines for ref in self.pin_refs[line["net"]]}
        pads = {ref: dict(pads=self.poses[ref, poses.get(ref, 0)]) for ref in refs}
        return trace_review(dict(lines=lines, vias=vias), pads)

    def offer(self, group, lines, vias, *, requires=None, spans=None, cost=0, reference=False):
        """One indivisible alternative, e.g. both polarities or an entire bus.

        spans are endpoint lengths including layer transitions, or extracted delays in a
        consistent unit. requires maps a moved ref to a pose index. No net-total inference.
        """
        key = ("route",group)
        self.groups[key]
        needs = {} if requires is None else dict(requires)
        if any(self.pose_id[r,i] in self.forbidden for r,i in needs.items()):
            return
        features = [_line(t) for t in lines] + [_via(v) for v in vias]
        if not features or min(f.radius for f in features) <= 0:
            raise ValueError("Empty route or non-positive copper width")
        for i,f in enumerate(features):
            if f.kind == "track" and f.layer not in self.pcb["copper"]:
                raise ValueError(f"Unknown layer {f.layer}")
            if any(self._conflict(f,b) for b in features[:i]):
                self.rejected[key]["internal clearance"] += 1
                return
        if self._blocked(features,key):
            return
        length = sum(f.geometry.length for f in features)
        uncovered = 0.0
        if reference:
            if self.references is None:
                raise ValueError("Reference copper is required for a protected path")
            self.priority.add(group)
            for f in features:
                if f.kind == "track":
                    # Width-aware length of missing adjacent reference, in mil.
                    copper = f.geometry.buffer(f.radius,cap_style="flat")
                    if f.layer not in self.references:
                        raise ValueError(f"Missing reference for layer {f.layer}")
                    uncovered += copper.difference(self.references[f.layer]).area/(2*f.radius)
            if self.antipad is not None:
                # A future foreign through via can cut the underlying reference even
                # when the signal layer itself passes ordinary track-to-via clearance.
                protected = [Feature("reference",0,f.net,f.geometry,f.radius+self.antipad,f.owner)
                             for f in features if f.kind=="track"]
                if any(self._conflict(a,b) for a in protected for b in features if b.kind=="via"):
                    self.rejected[key]["reference cut"] += 1
                    return
                features.extend(protected)
        if len(lines) > 1:
            # Prefer a clean escape at comparable length. Keep the only legal path
            # selectable, including an unavoidable detour around a foreign hole.
            review = self._review(lines, vias, needs)
            widths = defaultdict(float)
            for t in lines:
                lane = t["net"], t["layer"]
                widths[lane] = max(widths[lane], t["width"])
            cost += sum(widths[r["net"], r["layer"]]
                        for k in ("rightAngles", "acuteAngles", "shortChamfers", "inlineBumps", "necks")
                        for r in review[k])
        value = dict(lines=lines, vias=vias, length=length, uncovered=uncovered)
        self._store(key,features,value,needs,cost+length,{} if spans is None else dict(spans))

    def _locations(self, pin):
        ref = pin.rsplit(".",1)[0]
        if (ref,0) in self.pose_id:
            for r,idx in self.pose_id:
                if r == ref and self.pose_id[r,idx] not in self.forbidden:
                    yield self.pin(pin,idx), {ref:idx}
        else:
            yield self.pin(pin), {}

    def escape(self, pin, width, diameter, offsets, *, reference=False):
        """Reserve a real breakout, including all-layer via conflicts; not end-to-end routing."""
        self.groups["route",pin]
        for p, needs in self._locations(pin):
            if p["tht"] or not p["net"]:
                raise ValueError(f"Expected a connected SMD pad: {pin}")
            a = p["x"],p["y"]
            for dx,dy in offsets:
                b = a[0]+dx,a[1]+dy
                via = dict(net=p["net"],x=b[0],y=b[1],d=diameter,type=0)
                for points in _doglegs(a,b):
                    self.offer(pin, _segments(p["net"],p["layer"],width,points), [via],
                               requires=needs, reference=reference)

    def link(self, start, end, width, *, reference=False):
        """Test both 45° paths at all allowed endpoint poses on the same layer."""
        key = start+"→"+end
        self.groups["route",key]
        for a,first in self._locations(start):
            for b,last in self._locations(end):
                if a["net"] != b["net"] or not a["net"]:
                    raise ValueError(f"Different or empty nets {key}")
                if any(ref in first and first[ref]!=i for ref,i in last.items()):
                    continue
                if a["layer"] != b["layer"] or a["tht"] or b["tht"]:
                    raise ValueError("link requires same-layer SMD pads")
                for points in _doglegs((a["x"],a["y"]),(b["x"],b["y"])):
                    tracks = _segments(a["net"],a["layer"],width,points)
                    self.offer(key,tracks,[],requires={**first,**last},reference=reference,
                               spans={key:sum(_line(t).geometry.length for t in tracks)})
        return key

    def pair(self, group, positive, negative, width, gap, tolerance):
        """Co-route two same-layer paths at every allowed placement, against actual reference copper.

        positive, negative: (source_pin, target_pin). Larger bundles and multilayer
        breakouts can be submitted as one offer with their own endpoint metrics.
        """
        from easyboard.design.crosstalk import tracks, pair_coverage
        names = tuple(a+"→"+b for a,b in (positive,negative))
        slots = [list(self._locations(pin)) for pin in (*positive,*negative)]
        self.groups["route",group]
        count = len(self.choices)
        for combo in product(*slots):
            needs = {r:i for _,positions in combo for r,i in positions.items()}
            if any(needs[r]!=i for _,positions in combo for r,i in positions.items()):
                continue
            (a,b,c,d) = [p for p,_ in combo]
            if not (a["net"] and c["net"] and a["net"]==b["net"] and c["net"]==d["net"]
                    and a["net"]!=c["net"]):
                raise ValueError(f"Invalid pair connectivity {group}")
            if any(p["tht"] or p["layer"]!=a["layer"] for p in (a,b,c,d)):
                raise ValueError("pair requires four same-layer SMD pads")
            def paths(start,end):
                for points in _doglegs((start["x"],start["y"]),(end["x"],end["y"])):
                    yield _segments(start["net"], start["layer"], width, points)
            for pos,neg in product(paths(a,b),paths(c,d)):
                if any(_line(t).geometry.distance(_line(u).geometry)<width+gap-1e-7
                       for t in pos for u in neg):
                    self.rejected["route",group]["pair spacing"] += 1
                    continue
                lines = pos+neg
                copper = dict(lines=lines,copper=self.pcb["copper"])
                row, = pair_coverage({group:(a["net"],c["net"])}, tracks(copper))
                lengths = {n:sum(_line(t).geometry.length for t in leg)
                           for n,leg in zip(names,(pos,neg))}
                split = sum(t["straightMm"]-t["parallelMm"] for t in row["legs"])/.0254
                self.offer(group,lines,[],requires=needs,spans=lengths,reference=True,cost=split)
        if len(self.choices)>count:
            self.match(*names,tolerance)
        return names

    def match(self, first, second, tolerance):
        """Penalize excess relative to a per-path budget. Never pad a short path."""
        if tolerance < 0 or first == second:
            raise ValueError("Expected distinct paths and a non-negative tolerance")
        self.matches.append((first,second,tolerance))

    def solve(self):
        """Solve finite placement and routing choices jointly. Add spatial conflicts on demand."""
        n = len(self.choices)
        if not self.groups:
            raise ValueError("No jobs")
        rows = []
        for (kind,name),ids in self.groups.items():
            if kind == "pose" and self.forbidden.issuperset(ids):
                raise ValueError(f"No legal pose for {name}: {dict(self.rejected[kind,name])}")
            rows.append((dict.fromkeys(ids,1), int(kind=="pose"), 1))
        paths = defaultdict(dict)
        objects, owner = [], []
        for i,o in enumerate(self.choices):
            for ref,idx in o["requires"].items():
                rows.append(({i:1,self.pose_id[ref,idx]:-1}, -np.inf, 0))
            for key,length in o["spans"].items():
                if not math.isfinite(length) or length < 0:
                    raise ValueError(f"Invalid endpoint metric {key}")
                paths[key][i] = length
            objects.extend(o["features"])
            owner.extend([i]*len(o["features"]))
        for path,ids in paths.items():
            group = self.choices[next(iter(ids))]["group"]
            if set(self.groups[group]) != set(ids):
                raise ValueError(f"Ambiguous or incomplete path metrics {path}")
        for j,(first,second,tol) in enumerate(self.matches):
            if not paths[first] or not paths[second]:
                raise ValueError(f"Missing path alternatives for {first}, {second}")
            for plus,minus in ((paths[first],paths[second]),(paths[second],paths[first])):
                # If the opposite path is absent, the skew is unknown. Do not compare to zero.
                limit = max(plus.values())
                weights = dict(plus)
                for i,v in minus.items():
                    weights[i] = weights.get(i,0) - v + limit
                weights[n+j] = -1
                rows.append((weights,-np.inf,limit+tol))
        size = n+len(self.matches)
        if n == 0:
            return self._result([],0)
        integrality = np.zeros(size)
        integrality[:n] = 1
        upper = np.ones(size)
        upper[list(self.forbidden)] = 0
        upper[n:] = np.inf
        tree = STRtree([o.geometry for o in objects])
        reach = self.margin + max((o.radius for o in objects), default=0)
        explored = set()
        conflicts = defaultdict(set)
        def add_conflicts(selected):
            count = len(conflicts)
            for i in selected:
                if i in explored:
                    continue
                explored.add(i)
                for f in self.choices[i]["features"]:
                    for k in tree.query(f.geometry, predicate="dwithin", distance=reach+f.radius):
                        j = owner[k]
                        if j in explored or self.choices[i]["group"] == self.choices[j]["group"]:
                            continue
                        if self._conflict(f, objects[k]):
                            conflicts[i,self.choices[j]["group"]].add(j)
            return len(conflicts) > count

        goals = np.zeros((4,size))
        for i,o in enumerate(self.choices):
            goals[1,i] = -1
            if o["group"][0] == "route":
                if o["group"][1] in self.priority:
                    goals[0,i] = -1
                goals[2,i] = o["value"]["uncovered"]
                goals[3,i] = self.via_pitch * len(o["value"]["vias"])
            goals[3,i] += o["cost"]
        goals[2,n:] = 1
        # Keep the maximum jointly feasible set. Within it first minimize reference loss
        # and excess skew, then copper length, through vias and motion.
        for goal in goals:
            if not np.any(goal):
                continue
            while True:
                # At most one option per group: combine conflicting alternatives into a clique.
                matrix = rows + [(dict.fromkeys([i,*ids],1),-np.inf,1)
                                 for (i,_),ids in conflicts.items()]
                entries = [(r,i,v) for r,(row,_,_) in enumerate(matrix) for i,v in row.items()]
                rr,cc,vv = zip(*entries)
                a = coo_matrix((vv,(rr,cc)),shape=(len(matrix),size)).tocsc()
                solution = milp(goal,integrality=integrality,bounds=Bounds(0,upper),
                                constraints=LinearConstraint(a,[l for _,l,_ in matrix],[h for _,_,h in matrix]),
                                options={"mip_rel_gap":0.0})
                if not solution.success:
                    raise ValueError(f"Joint placement/routing: {solution.message}")
                chosen = np.flatnonzero(solution.x[:n] > .5).tolist()
                if not add_conflicts(chosen):
                    break
            rows.append(({i:goal[i] for i in np.flatnonzero(goal)},-np.inf,solution.fun+1e-7))
        chosen_set = set(chosen)
        selected = {self.choices[i]["group"] for i in chosen}
        for (i,other),ids in conflicts.items():
            group = self.choices[i]["group"]
            if i in chosen_set and other not in selected:
                self.rejected[other][group[1]] += len(ids)
            if group not in selected and ids.intersection(chosen_set):
                self.rejected[group][other[1]] += 1
        return self._result(chosen,sum(map(len,conflicts.values())))

    def _result(self, chosen, conflicts):
        values = {self.choices[i]["group"]:self.choices[i]["value"] for i in chosen}
        spans = {k:v for i in chosen for k,v in self.choices[i]["spans"].items()}
        poses = {r:v["index"] for (k,r),v in values.items() if k=="pose"}
        routes = {r:v for (k,r),v in values.items() if k=="route"}
        # A corner can appear only after connecting two separately valid offers.
        lines = [line for r in routes.values() for line in r["lines"]]
        vias = [via for r in routes.values() for via in r["vias"]]
        nets = {t["net"] for t in lines} | {v["net"] for v in vias}
        lines.extend(t for t in self.pcb["lines"] if t["net"] in nets)
        vias.extend(v for v in self.pcb["vias"] if v["net"] in nets)
        return dict(poses={r:v for (k,r),v in values.items() if k=="pose"},
                    routes=routes, traceReview=self._review(lines, vias, poses),
                    unresolved=[r for k,r in self.groups if k=="route" and (k,r) not in values],
                    conflicts=conflicts, spans=spans,
                    timing=[dict(first=a,second=b,tolerance=t,delta=abs(spans[a]-spans[b])
                                 if a in spans and b in spans else None) for a,b,t in self.matches],
                    obstacles={r:dict(c.most_common()) for (_,r),c in self.rejected.items()})
