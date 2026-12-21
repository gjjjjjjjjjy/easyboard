"""Screen final straight copper in mil. Only declared pairs enter the ngspice model."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import subprocess

from .critical import FAST_LABEL
from .sch_layout import is_ground, is_power

MM = 0.0254
FAST = re.compile(FAST_LABEL.pattern + r"|DPHY|CLK|(?:^|_)D[PNM+-]$", re.I)


def native(path: Path, uuid=None):
    from ..skills.easyboard.scripts.native_pours import read_board
    from .route_shape import native_lands

    footprints = {}
    uuid, rec = read_board(
        path, uuid, ("LINE", "ARC", "VIA", "NET", "LAYER", "LAYER_PHYS", "LAYER_FILL", "POUR", "POURED",
                     "COMPONENT", "ATTR", "PAD_NET"), footprints=footprints
    )
    pads, missing = native_lands(rec, footprints)
    copper = sorted(
        (
            x["layerId"]
            for x in rec["LAYER"].values()
            if x["use"] and x["layerType"] in ("TOP", "BOTTOM", "SIGNAL", "PLANE")
        ),
        key=lambda k: math.inf if k == 2 else k,
    )
    dielectrics = {x["layerId"] for x in rec["LAYER"].values() if x["layerType"] == "SUBSTRATE"}
    rows = []
    for key, value in sorted(rec["LAYER_PHYS"].items(), key=lambda x: x[1]["zIndex"]):
        lid = json.loads(key)[1]
        if lid in copper or lid in dielectrics:
            rows.append(dict(value, layerId=lid, kind="copper" if lid in copper else "dielectric"))
    planes = defaultdict(set)
    fills = []
    for layer in rec["LAYER_FILL"].values():
        for fill in layer["fill"]:
            if fill["path"]:
                planes[fill["layerId"]].add(fill["netName"])
                if fill["width"] == 0:
                    # Negative planes encode coordinates in mil and arc angles in tenths
                    # of a degree. Normalize both to the positive pour path format.
                    polygon = [[v if isinstance(v, str) else v / 10 for v in ring] for ring in fill["path"]]
                    fills.append(dict(layer=fill["layerId"], net=fill["netName"], polygon=polygon, fill=True))
    pairs = defaultdict(dict)
    for key, row in rec["NET"].items():
        name = row.get("differentialName")
        if name:
            sign = row.get("isPositiveNet")
            if type(sign) is not bool or sign in pairs[name]:
                raise ValueError(f"{name} 差分极性不明确")
            pairs[name][sign] = json.loads(key)[1]
    declared = []
    for name, pair in pairs.items():
        if len(pair) != 2:
            raise ValueError(f"{name} 差分对成员不全")
        declared.append(dict(name=name, positiveNet=pair[True], negativeNet=pair[False]))
    lines = [
        dict(
            net=z["netName"],
            layer=z["layerId"],
            x0=z["startX"],
            y0=z["startY"],
            x1=z["endX"],
            y1=z["endY"],
            width=z["width"],
            id=k,
        )
        for k, z in rec["LINE"].items()
        if z["layerId"] in copper
    ]
    for k, pour in rec["POUR"].items():
        if k in rec["POURED"]:
            for f in rec["POURED"][k]["pourFill"]:
                if f["fill"]:
                    fills.append(
                        dict(layer=pour["layerId"], net=pour["netName"], polygon=f["path"], fill=True)
                    )
    return dict(
        pcbUuid=uuid,
        pads=pads,
        missingLands=missing,
        lines=lines,
        vias=[dict(net=v["netName"], x=v["centerX"], y=v["centerY"], d=v["viaDiameter"])
              for v in rec["VIA"].values()],
        copper=copper,
        physicalStackup=dict(unit="mil", layers=rows),
        planeNets={str(l): sorted(ns) for l, ns in planes.items()},
        fills=fills,
        nativeNetworks=dict(pairs=declared),
        arcNets=sorted({a["netName"] for a in rec["ARC"].values()}),
    )


def declarations(pcb):
    """Use the actual PCB names, keeping unconfirmed fast candidates separate."""
    pairs = {}
    owners = {}
    for row in pcb.get("nativeNetworks", {}).get("pairs", []):
        name = row["name"]
        legs = (row["positiveNet"], row["negativeNet"])
        if (
            not name
            or len(set(legs)) != 2
            or not all(legs)
            or name in pairs
            or any(n in owners for n in legs)
        ):
            raise ValueError(f"差分分配冲突 {name}")
        pairs[name] = legs
        owners.update(dict.fromkeys(legs, name))
    return pairs, owners


@dataclass(frozen=True)
class Track:
    net: str
    layer: int
    width: float
    a: complex
    b: complex

    @property
    def axis(self):
        u = (self.b - self.a) / abs(self.b - self.a)
        if abs(u.real) >= abs(u.imag):
            return u if u.real > 0 else -u
        return u if u.imag < 0 else -u


def tracks(pcb):
    # Collapse collinear subdivisions before ranking so a different editor split
    # does not hide a long parallel run.
    bins = defaultdict(list)
    for row in pcb["lines"]:
        n = row["net"]
        if not n or row["layer"] not in pcb["copper"]:
            continue
        t = Track(n, row["layer"], row["width"], complex(row["x0"], row["y0"]), complex(row["x1"], row["y1"]))
        if t.a == t.b:
            continue
        if not all(map(math.isfinite, (t.width, abs(t.a), abs(t.b)))) or t.width <= 0:
            raise ValueError(f"{n} 走线尺寸无效")
        u = t.axis
        a, b = sorted([t.a / u, t.b / u], key=lambda c: c.real)
        bins[n, t.layer, t.width, round(u.real, 8), round(u.imag, 8), round(a.imag, 4)].append(
            (a.real, b.real)
        )
    for (net, layer, w, x, y, v), spans in bins.items():
        u = complex(x, y)
        spans.sort()
        start, stop = spans[0]
        for a, b in spans[1:]:
            if a > stop + 0.0001:
                yield Track(net, layer, w, complex(start, v) * u, complex(stop, v) * u)
                start = a
            stop = max(stop, b)
        yield Track(net, layer, w, complex(start, v) * u, complex(stop, v) * u)


def _projection(a, b):
    """Project both extents onto a's axis and retain signed offsets at each end."""
    u = a.axis
    if abs((b.axis / u).imag) > math.sin(math.radians(1)):
        return
    x, y = sorted((a.a / u, a.b / u), key=lambda p: p.real)
    c, d = sorted((b.a / u, b.b / u), key=lambda p: p.real)
    lo, hi = max(x.real, c.real), min(y.real, d.real)
    if hi <= lo:
        return
    slope = (d.imag - c.imag) / (d.real - c.real)
    p, q = [c.imag - x.imag + slope * (w - c.real) for w in (lo, hi)]
    return lo, hi, p, q


def proximity(a, b):
    """Negative signed gap means broadside overlap."""
    window = _projection(a, b)
    if window is None:
        return
    lo, hi, p, q = window
    distance = 0 if p * q <= 0 else min(abs(p), abs(q))
    return lo, hi, distance - (a.width + b.width) / 2


def _parallel_mm(leg, mate):
    """同层且平行的投影并集。3 倍较窄线宽只定义统计窗口，不设合格比例。"""
    spans = []
    for other in mate:
        if leg.layer != other.layer:
            continue
        overlap = _projection(leg, other)
        if overlap is None:
            continue
        a, b, p, q = overlap
        low = (leg.width + other.width) / 2
        high = low + 3 * min(leg.width, other.width)
        if abs(q - p) < 1e-8:
            if low <= abs(p) <= high:
                spans.append((a, b))
            continue
        # 微斜段只统计实际落入窗口的部分。
        for sign in (-1, 1):
            left, right = sorted(a + (sign*d - p) * (b-a) / (q-p) for d in (low, high))
            if left < b and right > a:
                spans.append((max(a, left), min(b, right)))
    length, end = 0.0, -math.inf
    for a, b in sorted(spans):
        length += max(0, b - max(a, end))
        end = max(end, b)
    return length * MM


def pair_coverage(pairs, lines):
    """量 P、N 两极各自的近邻覆盖，避免用总长差代替配对走向。"""
    by_net = defaultdict(list)
    for line in lines:
        by_net[line.net].append(line)
    results = []
    for name, (p, n) in pairs.items():
        legs = []
        for net, mate in ((p, n), (n, p)):
            segments = by_net[net]
            length = sum(abs(s.b - s.a) for s in segments) * MM
            parallel = sum(_parallel_mm(s, by_net[mate]) for s in segments)
            legs.append(dict(net=net, straightMm=round(length, 4), parallelMm=round(parallel, 4),
                             coveragePct=round(100 * parallel / length, 2) if length else None))
        results.append(dict(name=name, legs=legs))
    return results


def separated_pairs(rows):
    return [r["name"] for r in rows if all(leg["coveragePct"] == 0 for leg in r["legs"])]


def pair_summary(rows):
    if not rows:
        return ""
    measured = [(leg["coveragePct"], leg["net"]) for row in rows for leg in row["legs"]
                if leg["coveragePct"] is not None]
    msg = f" · {len(rows)} 对直段同层平行覆盖（间隙≤3 倍较窄线宽）"
    if measured:
        pct, net = min(measured)
        msg += f"最低 {net} {pct:g}%"
    missing = 2 * len(rows) - len(measured)
    if missing:
        msg += f" 缺直段 {missing} 极"
    separated = separated_pairs(rows)
    if separated:
        msg += f" 无近邻平行直段 {len(separated)} 对（{'、'.join(separated[:3])}）"
    return msg


def scan(pcb, lines, owners, focus, minimum, gap):
    levels = {lid: i + 1 for i, lid in enumerate(pcb["copper"])}
    names = set(pcb.get("fastNets", [])) | set(owners) | set(focus)
    relevant = {
        t.net
        for t in lines
        if t.net in names or (FAST.search(t.net) and not is_ground(t.net) and not is_power(t.net))
    }
    if not relevant:
        return []
    # A sweep on the board X extent bounds the search, including vertical tracks.
    longest = max((t.width for t in lines), default=0)
    radius = gap + longest if gap is not None else 5 * longest
    items = sorted(
        (
            t
            for t in lines
            if abs(t.b - t.a) * MM >= minimum
            and (t.net in relevant or not (is_ground(t.net) or is_power(t.net)))
        ),
        key=lambda t: min(t.a.real, t.b.real),
    )
    best = {}
    for i, a in enumerate(items):
        edge = max(a.a.real, a.b.real) + radius
        for j in range(i + 1, len(items)):
            b = items[j]
            if min(b.a.real, b.b.real) > edge:
                break
            if a.net == b.net or abs(levels[a.layer] - levels[b.layer]) > 1:
                continue
            if a.net not in relevant and b.net not in relevant:
                continue
            na, nb = owners.get(a.net), owners.get(b.net)
            if na and na == nb:
                continue
            if focus and not all(s in (na, nb, a.net, b.net) for s in focus):
                continue
            if min(a.a.imag, a.b.imag) > max(b.a.imag, b.b.imag) + radius:
                continue
            if min(b.a.imag, b.b.imag) > max(a.a.imag, a.b.imag) + radius:
                continue
            first, second = sorted((a, b), key=lambda t: (levels[t.layer], owners.get(t.net, t.net), t.net))
            match = proximity(first, second)
            if match is None:
                continue
            lo, hi, g = match
            width = max(a.width, b.width)
            length = (hi - lo) * MM
            if length < minimum or g > (gap if gap is not None else 4 * width):
                continue
            u = first.axis
            names2 = [owners.get(t.net, t.net) for t in (first, second)]
            lyr = [levels[t.layer] for t in (first, second)]
            direction = round(math.degrees(math.atan2(u.imag, u.real))) % 180
            key = (*names2, *lyr, direction)
            score = length / (1 + max(g, 0) / width) ** 2
            if key in best and best[key][0]["priority"] >= score:
                continue
            center = u * complex((lo + hi) / 2, (first.a / u).imag)
            risk = dict(
                groups=names2,
                nets=[first.net, second.net],
                layers=lyr,
                angleDeg=direction,
                xyMil=[round(center.real, 3), round(center.imag, 3)],
                parallelMm=round(length, 5),
                projectedGapMil=round(g, 4),
                priority=round(score, 6),
            )
            best[key] = (risk, first, second, lo, hi)
    return sorted(best.values(), key=lambda item: -item[0]["priority"])


def stack_section(pcb, levels):
    """Only model a stripline region bounded by the same two actual reference planes."""
    stack = pcb.get("physicalStackup", {})
    rows = [q for q in stack.get("layers", []) if q["kind"] in ("copper", "dielectric")]
    copper = pcb["copper"]
    unit = stack.get("unit")
    indices = [i for i, row in enumerate(rows) if row["kind"] == "copper"]
    if (
        unit not in ("mil", "mm")
        or not indices
        or indices[0] != 0 or indices[-1] != len(rows) - 1
        or [rows[i].get("layerId") for i in indices] != copper
        or any(b - a < 2 for a, b in zip(indices, indices[1:]))
    ):
        raise ValueError("缺完整物理叠层")
    planes = {k: set(v) for k, v in pcb.get("planeNets", {}).items()}
    # Positive fills have no LAYER_FILL record. Count only an actual ground-only level.
    signal = {line["layer"] for line in pcb["lines"]}
    for q in pcb.get("fills", []):
        k = str(q["layer"])
        if q["fill"] and q["layer"] not in signal and q["polygon"]:
            planes.setdefault(k, set()).add(q["net"])

    def ground(i):
        nets = planes.get(str(copper[i - 1]), [])
        return len(nets) == 1 and is_ground(next(iter(nets)))

    before = [i for i in range(1, min(levels)) if ground(i)]
    after = [i for i in range(max(levels) + 1, len(copper) + 1) if ground(i)]
    if not before or not after:
        raise ValueError("缺两侧参考地层或为外层")
    top, bot = before[-1], after[0]
    if planes[str(copper[top - 1])] != planes[str(copper[bot - 1])]:
        raise ValueError("两侧参考地网不同")
    if bot - top not in (2, 3) or any(
        str(copper[i - 1]) in pcb.get("planeNets", {}) for i in range(top + 1, bot)
    ):
        raise ValueError("该参考层组合需要单独建模")
    def number(x):
        return type(x) in (float, int) and math.isfinite(x) and x > 0

    # A copper gap can contain several prepreg plies. Combine only homogeneous
    # dielectrics in this lossless model, retaining the physical table verbatim.
    thickness, er = [], []
    for i in range(top - 1, bot - 1):
        plies = rows[indices[i] + 1:indices[i + 1]]
        if any(not number(p.get("thickness")) or not number(p.get("permittivity")) for p in plies):
            raise ValueError("缺介质厚度、铜厚或介电常数")
        if any(p["permittivity"] != plies[0]["permittivity"] for p in plies):
            raise ValueError("同一铜层间有不同介电常数，需要多介质模型")
        er.append(plies[0]["permittivity"])
        thickness.append(sum(p["thickness"] for p in plies))
        if i + 1 < bot - 1:
            metal = rows[indices[i + 1]]
            if not number(metal.get("thickness")):
                raise ValueError("缺介质厚度、铜厚或介电常数")
            thickness.append(metal["thickness"])
    scale = 1 if unit == "mil" else 1 / MM
    return top, [t * scale for t in thickness], er


def trace_path(candidates, u, start, end, offset):
    """Follow one unbranched conductor through length-tuning bends in projected order."""
    pieces = []
    for t in candidates:
        a, b = sorted((t.a / u, t.b / u), key=lambda z: z.real)
        if b.real <= start or a.real >= end or abs((t.axis / u).real) < 0.707:
            continue
        pieces.append((a, b, t.width))
    if not pieces:
        raise ValueError("缺同层伴线")

    def distance(row):
        a, b, _ = row
        s = min(b.real, max(a.real, (start + end) / 2))
        return abs((a + (b - a) * ((s - a.real) / (b.real - a.real))) - complex((start + end) / 2, offset))

    chain = [min(pieces, key=distance)]
    pieces.remove(chain[0])
    for side in (0, 1):
        while True:
            exposed = chain[-side][side]
            more = [e for e in pieces if abs(e[1 - side] - exposed) < 0.0003]
            if not more:
                break
            if len(more) > 1:
                raise ValueError("局部有支路")
            chain.insert(len(chain) if side else 0, more[0])
            pieces.remove(more[0])
    return chain


def channel(window, lines, pairs, copper):
    """Clip to the common extent of all legs, subdividing at each bend."""
    _, first, _, _, _ = window[0]
    u = first.axis
    anchors = {}
    left, right = -math.inf, math.inf
    for risk, a, b, _, _ in window:
        for group, t in zip(risk["groups"], (a, b)):
            anchors[group] = t
            low, high = sorted(((t.a / u).real, (t.b / u).real))
            left, right = max(left, low), min(right, high)
    if right <= left:
        raise ValueError("缺共同平行段")
    paths = []
    for group, seed in anchors.items():
        for net in pairs[group]:
            selected = [q for q in lines if q.net == net and q.layer == seed.layer]
            path = trace_path(selected, u, left, right, ((seed.a + seed.b) / u).imag / 2)
            paths.append((copper.index(seed.layer) + 1, path))
    left = max([left] + [p[0][0].real for _, p in paths])
    right = min([right] + [p[-1][1].real for _, p in paths])
    if right <= left:
        raise ValueError("两对线的各极未在同区平行")
    boundaries = sorted(
        {left, right} | {b.real for _, path in paths for _, b, _ in path if left < b.real < right}
    )
    sections = []
    for lo, hi in zip(boundaries, boundaries[1:]):
        if hi - lo < 0.0003:
            continue
        steps = math.ceil((hi - lo) / 45)
        for i in range(steps):
            x = lo + (i + 0.5) * (hi - lo) / steps
            section = []
            for ly, path in paths:
                rows = [row for row in path if row[0].real - 0.0001 <= x <= row[1].real + 0.0001]
                if len(rows) != 1:
                    raise ValueError("截面无法定位单一导线")
                a, b, w = rows[0]
                slope = (b.imag - a.imag) / (b.real - a.real)
                y = a.imag + (x - a.real) * slope
                section.append((ly, y - w / 2, y + w / 2, math.hypot(1, slope)))
            sections.append((x, (hi - lo) * MM / steps, section))
    if not sections:
        raise ValueError("无可用截面")
    return list(anchors), u, sections


def windows(found, pairs):
    """Two neighboring victims on the same run can share one deck."""
    found = [
        h
        for h in found
        if all(group in pairs and net in pairs[group] for group, net in zip(h[0]["groups"], h[0]["nets"]))
    ]
    used = set()
    for i, hit in enumerate(found):
        risk, a, _, lo, hi = hit
        if i in used:
            continue
        bundle = [hit]
        for j in range(i + 1, len(found)):
            other, b, _, l, h = found[j]
            if (
                j in used
                or a.net == b.net
                or risk["groups"][0] != other["groups"][0]
                or risk["layers"] != other["layers"]
                or risk["angleDeg"] != other["angleDeg"]
                or abs(a.axis - b.axis) > 1e-5
            ):
                continue
            if min(hi, h) - max(lo, l) > 0.9 * max(hi - lo, h - l):
                bundle.append(found[j])
                used.add(j)
                break
        # Priority picks the window. Keep the common pair first and the neighbor
        # order stable across reroutes, including the simultaneous reverse drive.
        yield sorted(bundle, key=lambda hit: pairs[hit[0]["groups"][1]])


def _simulate(pcb, stack, groups, axis, sections, rise_ps):
    from tempfile import TemporaryDirectory
    from ..sim import find_ngspice, run_ngspice

    exe = find_ngspice()
    if not exe:
        raise ValueError("缺 ngspice")
    from .coupling import deck

    text, terms, stop = deck(pcb, stack, (groups, axis, sections), rise_ps)
    with TemporaryDirectory(prefix="easyboard-si-") as tmp:
        cir = Path(tmp) / "coupling.cir"
        cir.write_text(text, encoding="ascii")
        run = run_ngspice(cir, exe=exe)
    if not run["ok"]:
        raise ValueError(run["error"])
    v = run["values"]

    def peak(key):
        if key not in v or not math.isfinite(v[key]):
            raise ValueError(f"ngspice 缺有效量测 {key}")
        return round(v[key], 3)

    if any(peak(k) < stop - 0.01 for k in ["forward_end", "reverse_end"]):
        raise ValueError("ngspice 瞬态未跑完")

    def row(source, victim, near, far):
        return dict(drive=source, quiet=victim, nextMvPerV=peak(near), fextMvPerV=peak(far))

    result = [row([groups[0]], g, f"forward_b{i}", f"forward_a{i}") for i, g in enumerate(groups[1:], 1)]
    result.append(row(groups[1:], groups[0], "reverse_a0", "reverse_b0"))
    return dict(
        groups=groups,
        spanMm=round(sum(s[1] for s in sections), 5),
        segments=len(sections),
        risePs=rise_ps,
        legOhm=terms,
        dielectricEr=stack[2],
        stackMil=stack[1],
        peaks=result,
    )


def _screen(pcb, focus):
    pairs, owners = declarations(pcb)
    lines = list(tracks(pcb))
    found = scan(pcb, lines, owners, focus, 0.5, None)
    result = dict(pairCoverage=pair_coverage(pairs, lines), candidates=[h[0] for h in found], arcNets=pcb.get("arcNets", []), models=[], notes=[])
    if "pcbUuid" in pcb:
        result["pcbUuid"] = pcb["pcbUuid"]
    available = {}
    for h in windows(found, pairs):
        risk = h[0][0]
        try:
            stack = stack_section(pcb, risk["layers"])
        except ValueError as exc:
            if str(exc) not in result["notes"]:
                result["notes"].append(str(exc))
            continue
        key = (
            tuple(tuple(pairs[g]) for g in dict.fromkeys(n for item in h for n in item[0]["groups"])),
            tuple(risk["layers"]),
            risk["angleDeg"],
        )
        available[key] = (h, stack)
    if any(n not in owners for risk in result["candidates"] for n in risk["nets"]):
        result["notes"].append("含单端或未分配网络，仅量几何")
    return pairs, lines, available, result


def _priority(available):
    # Budget for local solves, never a design-rule limit. Cover both coupling directions.
    first = {}
    for key in available:
        first.setdefault(len(set(key[1])), key)
    return list(dict.fromkeys([*first.values(), *available]))[:3]


def assess(pcb, previous=None, *, focus=(), rise_ps=60):
    """Pair by net names, physical layers and direction, never by the size of the result."""
    if not math.isfinite(rise_ps) or rise_ps <= 0:
        raise ValueError("上升时间应为正数")
    if previous is not None and pcb.get("pcbUuid") != previous.get("pcbUuid"):
        raise ValueError("两次复量的 PCB UUID 不同")
    inputs = [pcb] if previous is None else [pcb, previous]
    screens = [_screen(data, focus) for data in inputs]
    keys = list(dict.fromkeys(k for s in screens for k in _priority(s[2])))
    for data, (pairs, lines, available, result) in zip(inputs, screens):
        for key in keys:
            if key not in available:
                continue
            hits, stack = available[key]
            try:
                args = channel(hits, lines, pairs, data["copper"])
                model = _simulate(data, stack, *args, rise_ps)
                model.update(layers=list(key[1]), angleDeg=key[2], nets=list(key[0]))
                result["models"].append(model)
            except ImportError as exc:
                result["notes"].insert(0, f"缺少仿真依赖 {exc.name}，安装 easyboard[si]")
                break
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                result["notes"].insert(0, f"{'/'.join(hits[0][0]['groups'])} 未完成仿真 {exc}")
        if result["models"]:
            result["assumptions"] = (
                "局部无损带状线，参考地与附近电源铜视作交流地。1 V 差分入射阶跃，10–90% 上升时间，两端按每线 legOhm 电阻匹配。反向多路为同步同向。未计过孔、圆弧、连接器和收发器。"
            )
        result["summary"] = summary(result) + pair_summary(result["pairCoverage"])
    result = screens[0][3]
    if previous is not None:
        old = screens[1][3]
        result["previous"] = old

        def rows(data):
            for model in data["models"]:
                for index, peak in enumerate(model["peaks"]):
                    yield (tuple(model["nets"]), tuple(model["layers"]), model["angleDeg"], index), peak

        before = dict(rows(old))
        changes = []
        for key, p in rows(result):
            if key in before:
                changes.append(
                    dict(
                        drive=p["drive"],
                        quiet=p["quiet"],
                        layers=key[1],
                        angleDeg=key[2],
                        nextMvPerV=[before[key]["nextMvPerV"], p["nextMvPerV"]],
                        fextMvPerV=[before[key]["fextMvPerV"], p["fextMvPerV"]],
                    )
                )
        result["changes"] = changes
        if not changes:
            result["summary"] += " · 无同条件可比仿真"
            return result

        # Keep the largest improvement and each end's largest increase.
        # A reduction in NEXT can coincide with increased FEXT on the same run.
        deltas = [
            (b - a, label, row, a, b)
            for row in changes
            for label, (a, b) in (("近端", row["nextMvPerV"]), ("远端", row["fextMvPerV"]))
        ]
        best = min(deltas, key=lambda d: d[0])
        shown = [best] if best[0] < 0 else []
        for end in ("近端", "远端"):
            change = max((d for d in deltas if d[1] == end), key=lambda d: d[0])
            if change[0] > 0:
                shown.append(change)
        for _, label, row, a, b in shown:
            digits = 3 if round(a, 1) == round(b, 1) else 1
            result["summary"] += f" · {label} {'+'.join(row['drive'])}→{row['quiet']} {a:.{digits}f}→{b:.{digits}f}"
    return result


def summary(result):
    count = len(result["candidates"])
    if not count:
        return "直段未见候选" + ("，圆弧另核" if result["arcNets"] else "")
    text = f"直段候选 {count} 组"
    models = result["models"]
    if models:
        worst = max((p for m in models for p in m["peaks"]), key=lambda p: p["nextMvPerV"])
        text += f" · ngspice {len(models)} 区 {models[0]['risePs']:g} ps，近端峰值 {worst['nextMvPerV']:.1f} mV/V（{'+'.join(worst['drive'])}→{worst['quiet']}）"
    else:
        first = result["candidates"][0]
        text += f" · 仅几何 {'/'.join(first['nets'])} 平行 {first['parallelMm']:.2f} mm"
    if result["notes"]:
        text += (" · 其他候选 " if models else " · ") + "，".join(result["notes"][:2])
    if result["arcNets"]:
        text += " · 圆弧另核"
    return text


def live_review(spec, paths, metrics, pcb):
    """Map the spec's declared legs to copper names read back from the actual pads."""
    native_pairs = pcb["nativeNetworks"]["pairs"]
    fast = set(paths["fast"]) | set(paths["usb"])
    if not native_pairs and not fast and not any(FAST.search(t["net"]) for t in pcb["lines"] if t["net"]):
        return None
    if "copper" not in pcb:
        return dict(summary="缺实际铜层顺序，无法筛选邻线")
    assignments = list(native_pairs)
    existing = {(p["positiveNet"], p["negativeNet"]) for p in assignments}
    for p in spec.differential_pairs:
        if p.positive in metrics and p.negative in metrics:
            legs = metrics[p.positive]["actual"], metrics[p.negative]["actual"]
            if legs not in existing:
                assignments.append(dict(name=p.name, positiveNet=legs[0], negativeNet=legs[1]))
    data = dict(
        pcb,
        nativeNetworks=dict(pairs=assignments),
        fastNets=[metrics[n]["actual"] for n in fast if n in metrics],
    )
    try:
        result = assess(data)
    except ValueError as exc:
        return dict(summary=f"串扰未量测，{exc}")
    if result["candidates"] or result["pairCoverage"]:
        return result
