"""Probe an EasyEDA Pro 2/4/6/8 copper layer order zip with plated through holes.

Coordinates are in mm in the Gerber coordinate system. The cut is applied to
an in-memory copper image. The input zip is never written.
"""
import argparse
import itertools
import json
from pathlib import PurePosixPath
from zipfile import ZipFile

from gerbonara import graphic_primitives as gp
from gerbonara.excellon import ExcellonFile
from gerbonara.rs274x import GerberFile
from gerbonara.utils import MM, approximate_arc
from shapely import make_valid, union_all
from shapely.geometry import GeometryCollection, LineString, Point, Polygon, box
from shapely.strtree import STRtree

LAYERS = ("GTL", "G1", "G2", "GBL")


def primitive(p):
    if isinstance(p, gp.Circle):
        return Point(p.x, p.y).buffer(p.r, quad_segs=32)
    if isinstance(p, gp.Line):
        return LineString([(p.x1, p.y1), (p.x2, p.y2)]).buffer(p.width / 2, quad_segs=32)
    if isinstance(p, gp.Arc):
        # Stroke the centerline. For a bend radius equal to half the trace
        # width, the inside edge is a point and has no arc to tessellate.
        points = list(approximate_arc(p.cx, p.cy, p.x1, p.y1, p.x2, p.y2, p.clockwise, max_error=.0001))
        points[-1] = (p.x2, p.y2)
        return LineString(points).buffer(p.width / 2, quad_segs=48)
    arc = p.to_arc_poly()
    coords = arc.approximate_arcs(max_error=.001).outline if any(arc.arc_centers) else arc.outline
    return make_valid(Polygon(coords))


def read_artwork(archive):
    images = {}
    files = [PurePosixPath(n) for n in archive.namelist()]
    inner = sorted(int(f.suffix[2:]) for f in files if f.suffix.upper().startswith(".G") and f.suffix[2:].isdigit())
    if len(inner) not in (0, 2, 4, 6) or inner != list(range(1, len(inner) + 1)):
        raise ValueError(f"下单包内铜层需从 G1 连续编号且唯一，读到 {inner}")
    for layer in ("GTL", *(f"G{k}" for k in inner), "GBL"):
        name, = [f for f in files if f.suffix.upper() == "." + layer]
        film = GerberFile.from_string(archive.read(str(name)).decode("ascii"))
        surface = GeometryCollection()
        primitives = (p for obj in film.objects for p in obj.to_primitives(unit=MM))
        for dark, group in itertools.groupby(primitives, key=lambda p: p.polarity_dark):
            shape = union_all([primitive(p) for p in group])
            surface = surface.union(shape) if dark else surface.difference(shape)
        images[layer] = surface
    drill_files = [f for f in files if f.suffix.upper() in {".DRL", ".XLN", ".EXC"}]
    drills = {f.name: f for f in drill_files}
    if len(drills) != len(drill_files):
        raise ValueError(f"钻孔文件重名，需确认唯一的下单版本：{drill_files}")
    plated = "Drill_PTH_Through.DRL"
    plain = "Drill_NPTH_Through.DRL"
    via_table = "Drill_PTH_Through_Via.DRL"
    if plated not in drills or set(drills) - {plated, plain, via_table}:
        raise ValueError(f"需要已核对的通孔下单包，钻孔文件为 {list(drills)}")
    def openings(name):
        drill = ExcellonFile.from_string(archive.read(str(drills[name])).decode("ascii"), plated=name != plain)
        return [union_all([primitive(p) for p in obj.to_primitives(unit=MM)]) for obj in drill.objects]

    plated_holes = openings(plated)
    if via_table in drills:
        # 4.1.126 可同时导出总电镀孔表和过孔子表。核对几何完全相同，再只按总表计数。
        tree = STRtree(plated_holes)
        for hole in openings(via_table):
            if not any(plated_holes[i].equals(hole) for i in tree.query(hole)):
                raise ValueError(f"过孔子表与总电镀孔表的坐标或孔径不符：{hole.bounds}")
    barrels = [hole.boundary for hole in plated_holes]
    holes = plated_holes + (openings(plain) if plain in drills else [])
    void = union_all(holes)
    return {k: image.difference(void) for k, image in images.items()}, barrels


def polygons(g):
    if g.geom_type == "Polygon":
        yield g
    elif hasattr(g, "geoms"):
        for member in g.geoms:
            yield from polygons(member)


def _copper_contacts(images, barrels, probes):
    shapes, owners = [], []
    for layer, surface in images.items():
        for poly in polygons(surface):
            shapes.append(poly)
            owners.append(layer)
    tree = STRtree(shapes)
    groups = []
    for wall in barrels:
        contacts = sorted(int(i) for i in tree.query(wall, predicate="intersects")
                          if shapes[i].intersection(wall).length > 0)
        if len(contacts) > 1:
            groups.append((wall, contacts))
    targets = []
    for layer, x, y in probes:
        matches = [int(i) for i in tree.query(Point(float(x),float(y)),predicate="within") if owners[i] == layer]
        if len(matches) != 1:
            raise ValueError(f"探测点必须落在一块实铜内部，请避开孔心与铜边：{(layer,x,y)}")
        targets.append(matches[0])
    return owners, groups, targets


def components(images, barrels, probes):
    owners, groups, targets = _copper_contacts(images, barrels, probes)
    parent = list(range(len(owners)))
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for _, contacts in groups:
        for i in contacts[1:]:
            parent[root(i)] = root(contacts[0])
    return [root(i) for i in targets]


def copper_witness(images, barrels, start, end):
    """One real conductive connection using the fewest plated-hole crossings. No impedance model."""
    from collections import deque
    owners, groups, (a,b) = _copper_contacts(images,barrels,[start,end])
    adjacent = [[] for _ in owners]
    for hole, contacts in groups:
        for x,y in itertools.combinations(contacts,2):
            adjacent[x].append((y,hole))
            adjacent[y].append((x,hole))
    queue = deque([a])
    previous = {a:None}
    while queue and b not in previous:
        x = queue.popleft()
        for y,hole in adjacent[x]:
            if y not in previous:
                previous[y] = (x,hole)
                queue.append(y)
    if b not in previous:
        return {"connected":False,"crossings":[]}
    route = []
    y = b
    while y != a:
        x,hole = previous[y]
        route.append({"fromLayer":owners[x],"toLayer":owners[y],
                      "holeCenterMm":[round(hole.centroid.x,5),round(hole.centroid.y,5)]})
        y = x
    return {"connected":True,"sameCopperPiece":a==b,"crossings":list(reversed(route))}


def island_spacing(images, barrels, local, main, layer, bounds):
    """量虚拟开路后属于两侧的真实铜面之间的间隙。bounds 为预定汇合点外的测量区域。"""
    from shapely.ops import nearest_points
    x0,y0,x1,y1 = bounds
    if x0 >= x1 or y0 >= y1:
        raise ValueError("测量窗口宽高须为正")
    pieces = list(polygons(images[layer].intersection(box(*bounds))))
    probes = [local,main] + [(layer,p.representative_point().x,p.representative_point().y) for p in pieces]
    group = components(images, barrels, probes)
    if group[0] == group[1]:
        raise ValueError("虚拟切割后地岛仍连着主地，无法分别量两侧铜面")
    sides = [[p for label,p in zip(group[2:],pieces) if label == key] for key in group[:2]]
    if not all(sides):
        return {"layer":layer, "windowMm":bounds, "measured":False,"reason":"测量窗口没有同时覆盖地岛和主地的铜面"}
    a,b = nearest_points(union_all(sides[0]),union_all(sides[1]))
    return {"layer":layer, "windowMm":bounds, "measured":True, "clearanceMm":a.distance(b),
            "atMm":[list(a.coords[0]),list(b.coords[0])]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("zip")
    for name in ("local", "vss", "main"):
        p.add_argument("--" + name, required=True, nargs=3, metavar=("LAYER", "X", "Y"))
    p.add_argument("--cut", required=True, nargs=5, metavar=("LAYER", "XMIN", "YMIN", "XMAX", "YMAX"))
    p.add_argument("--spacing-window", action="append", nargs=5, default=[], metavar=("LAYER","XMIN","YMIN","XMAX","YMAX"),
                   help="可重复。按层量目标汇合点之外的局地与主地铜面间隙（mm）。")
    p.add_argument("--explain-bypass",action="store_true",help="若虚切后仍相连，列出一条真实旁路经过的电镀孔与层；同片铜的路径没有跨孔。")
    a = p.parse_args()
    with ZipFile(a.zip) as archive:
        image, barrels = read_artwork(archive)
    layer, *xy = a.cut
    x0, y0, x1, y1 = map(float, xy)
    if x0 >= x1 or y0 >= y1:
        p.error("切口宽高须为正")
    cut = box(x0, y0, x1, y1)
    if layer != a.vss[0] or not cut.covers(Point(*map(float, a.vss[1:]))):
        p.error("切口应覆盖目标 VSS 探测点，取最终焊盘边界")
    before = components(image, barrels, [a.local, a.vss, a.main])
    image[layer] = image[layer].difference(cut)
    after = components(image, barrels, [a.local, a.main])
    connected = len(set(before)) == 1
    isolated = after[0] != after[1]
    windows = [island_spacing(image,barrels,a.local,a.main,name,list(map(float,coords)))
               for name,*coords in a.spacing_window] if isolated else []
    extra = {"bypass":copper_witness(image,barrels,a.local,a.main)} if a.explain_bypass and not isolated else {}
    print(json.dumps({**extra,"spacing":windows,"local": a.local, "vss": a.vss, "main": a.main, "cut": a.cut,
                      "connectedBeforeCut": connected, "isolatedAfterCut": isolated}))
    return 0 if connected and isolated else 1


if __name__ == "__main__":
    raise SystemExit(main())
