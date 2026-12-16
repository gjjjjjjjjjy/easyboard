"""Convert local PCB cross sections to ngspice lossless T elements (no transient solver)."""

from __future__ import annotations

from itertools import pairwise
import math
import re
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu
from scipy.constants import epsilon_0, c
from shapely import make_valid, union_all
from shapely.geometry import Polygon, LineString

from .physical_zones import pour_paths
from .sch_layout import is_ground, is_power


def grid(edges):
    # Edge aligned mesh, tighter spacing at copper edges. No free node inside copper.
    axis = [min(edges)]
    for a, b in pairwise(sorted(set(edges))):
        span = b - a
        n = math.ceil(max(3, min(14, span / 0.50 + 1), span / 1.25))
        g = np.linspace(-1.0, 1.0, n + 1)[1:]
        u = 0.5 + 0.5 * np.sinh(g * 2.1) / math.sinh(2.1)
        axis.extend(a + span * u)
        axis[-1] = b
    return np.array(axis)


def matrices(stack, eps, strips, m):
    yz = np.cumsum([0] + list(stack))
    xx = [e for layer, left, right in strips for e in [left, right]]
    if max(xx) - min(xx) > 600 or sum(stack) > 400:
        raise ValueError("截面跨度超过局部网格范围")
    xs = grid(xx + [min(xx) - 61, max(xx) + 61])
    ys = grid(list(yz))
    xx, yy = np.meshgrid(xs, ys)
    regions = {i: yz[2 * i - 1 : 2 * i + 1] for i in range(1, len(eps))}
    nx = len(xs)
    ny = len(ys)
    labels = np.full(xx.shape, -1)
    labels[[0, -1], :] = m
    labels[:, [0, -1]] = m
    for j, (ly, a, b) in enumerate(strips):
        lo, hi = regions[ly]
        mask = (xx >= a) & (xx <= b) & (yy >= lo) & (yy <= hi)
        if not mask.any() or (labels[mask] != -1).any():
            raise ValueError("截面导体相交或尺寸不足")
        labels[mask] = min(j, m)
    labels = labels.ravel()
    free = labels == -1
    idx = np.empty(len(labels), int)
    nf = free.sum()
    idx[free] = np.arange(nf)
    idx[~free] = nf + labels[~free]
    nd = idx.reshape(ny, nx)
    # Collapsed equipotential nodes. Sum conductance on either side of every grid edge.
    f = np.r_[nd[:, :-1].ravel(), nd[:-1].ravel()]
    t = np.r_[nd[:, 1:].ravel(), nd[1:].ravel()]
    hx, hy = np.diff(xs), np.diff(ys)
    if min(hx.min(), hy.min()) <= 0:
        raise ValueError("截面网格精度不足")
    reg = np.searchsorted(yz, (ys[1:] + ys[:-1]) * 0.5) - 1

    def average(x):
        return (np.r_[0, x] + np.r_[x, 0]) / 2

    def solve(e):
        weight = np.r_[np.outer(average(hy * e), 1 / hx).ravel(), np.outer(e / hy, average(hx)).ravel()]
        H = coo_matrix(
            (np.r_[weight, weight, -weight, -weight], (np.r_[f, t, f, t], np.r_[f, t, t, f])),
            shape=(nf + m + 1, nf + m + 1),
        ).tocsc()
        H.eliminate_zeros()
        X = H[:nf, nf : nf + m].toarray()
        q = H[nf : nf + m, nf : nf + m].toarray() - X.T @ splu(H[:nf, :nf], permc_spec="MMD_AT_PLUS_A").solve(
            X
        )
        if np.max(abs(q - q.T)) >= 1e-6 or np.linalg.eigvalsh(q).min() <= 0:
            raise ValueError("截面提取的电容矩阵非正定或不对称")
        return (q + q.T) * (0.5 * epsilon_0)

    # spaces in the patterned copper layers contain prepreg
    er = np.array(
        [eps[0], eps[1], eps[1], eps[1], eps[2]] if len(eps) == 3 else [eps[0], sum(eps) / 2, eps[1]]
    )
    C = solve(er[reg])
    Cvac = solve(np.ones(len(hy)))
    L = np.linalg.inv(Cvac) / c**2
    return L, C


def plane_cuts(pcb, top, eps, axis, sections):
    """Project nearby solid pours as AC references. Do not infer a plane from a boundary."""
    walls = {}
    for fill in pcb.get("fills", []):
        n = fill["net"]
        if not fill["fill"] or not (is_ground(n) or is_power(n)):
            continue
        idx = pcb["copper"].index(fill["layer"]) + 1 - top
        if 0 <= idx <= len(eps):
            rings = pour_paths(fill["polygon"])
            walls.setdefault(idx, []).append(make_valid(Polygon(rings[0], rings[1:])))
    for idx in [0, len(eps)]:
        if idx not in walls:
            raise ValueError("缺局部参考面实铺范围")
        reference = union_all(walls.pop(idx))
        for x, _, sec in sections:
            for _, a, b, _ in sec:
                edges = [complex(x, y) * axis for y in (a, b)]
                if not reference.covers(LineString([(v.real, v.imag) for v in edges])):
                    raise ValueError("截面处参考地有缺口")
    return [(k, union_all(shapes)) for k, shapes in walls.items()]


def cross_section(x, axis, section, walls, top):
    y0 = min(a for _, a, _, _ in section) - 50
    y1 = max(b for _, _, b, _ in section) + 50
    cut = LineString([(v.real, v.imag) for v in (complex(x, y0) * axis, complex(x, y1) * axis)])
    strips = [(ly - top, a, b) for ly, a, b, _ in section]
    for layer, geom in walls:
        piece = cut.intersection(geom)
        for seg in getattr(piece, "geoms", [piece]):
            if seg.length > 0:
                a, b = sorted((complex(*p) / axis).imag for p in (seg.coords[0], seg.coords[-1]))
                strips.append((layer, a, b))
    return strips


def modes(L, C):
    """v = A v_mode, i = inv(A).T i_mode, normalized to 50 ohm modal lines."""
    Q = np.linalg.cholesky(L)
    eigen, W = np.linalg.eigh(Q.T @ C @ Q)
    if min(eigen) <= 0:
        raise ValueError("模态延时无效")
    delay = np.sqrt(eigen)
    return np.linalg.inv(Q @ W @ np.diag(1 / np.sqrt(50 * delay))), delay


def deck(pcb, stack, channel, rise_ps):
    from shapely.errors import GEOSException

    try:
        return _deck(pcb, stack, channel, rise_ps)
    except (np.linalg.LinAlgError, GEOSException) as exc:
        raise ValueError(f"局部几何或参数矩阵无效 {exc}") from exc


def _deck(pcb, stack, channel, rise_ps):
    groups, axis, sections = channel
    top, thickness, eps = stack
    walls = plane_cuts(pcb, top, eps, axis, sections)
    # 90/100 ohms are assumed differential terminations, not compliance targets.
    terms = [45 if re.search("USB|TYPEC|SSRX|SSTX", n, re.I) else 50 for n in groups]
    net = ["EasyBoard local differential coupling", ".option reltol=1e-6 abstol=1e-10 vntol=1e-9 numdgt=12"]
    n = 2 * len(groups)
    prev = [f"a{i}" for i in range(n)]
    delay_ps = 0.0
    for p, (x, mm, sec) in enumerate(sections):
        strips = cross_section(x, axis, sec, walls, top)
        L, C = matrices(thickness, eps, strips, n)
        # Diagonal segments add self delay. Mutual terms use the parallel projection.
        for i, (_, _, _, slope) in enumerate(sec):
            L[i, i] *= slope
            C[i, i] *= slope
        V, d = modes(L, C)
        delay_ps += max(d) * mm * 1e9
        for j, t in enumerate(d):
            q = f"{p}_{j}"
            net.append(f"T{q} tl{q} 0 tr{q} 0 z0=50 td={mm*.001*t:.14g} rel=5 abs=1e20")
        for side, nodes in [("l", prev), ("r", [f"b{p}_{i}" for i in range(n)])]:
            for j, row in enumerate(V):
                u = f"{side}{p}_{j}"
                expr = "+".join(f"({val:.14g})*v({node})" for val, node in zip(row, nodes))
                net.extend([f"B{u} m{u} 0 v={expr}", f"V{u} m{u} t{u} 0"])
                net.extend(
                    f"F{u}_{h} {node} 0 V{u} {val:.14g}" for h, (val, node) in enumerate(zip(row, nodes))
                )
        prev = nodes
    # Drive from B, then from A. Separate transients let ngspice measure both ends.
    # Unit incident step at matched load = +/-0.5 V per leg.
    for i in range(n):
        net.extend([f"Ra{i} a{i} sa{i} {terms[i//2]}", f"Rb{i} {prev[i]} sb{i} {terms[i//2]}"])
    stop = math.ceil(10 * rise_ps + 6 * delay_ps)
    net.append("Vmode mode 0 0")
    for i in range(n):
        sign = 1 if i % 2 == 0 else -1
        net.append(f"Ba{i} sa{i} 0 v={sign if i>=2 else 0}*v(pulse)*v(mode)")
        net.append(f"Bb{i} sb{i} 0 v={sign if i<2 else 0}*v(pulse)*(1-v(mode))")
    net.append("Vin pulse 0 pwl(0 0")
    for i in range(-75, 76):
        v = (1 + math.erf(i * 2.563103131 / (30 * math.sqrt(2)))) / 2
        net.append(f"+ {(3+i/30)*rise_ps:.9g}p {v:.14g}")
    net.extend(["+ )", ".control", "set numdgt=10"])
    cases = [("forward", [0]), ("reverse", list(range(1, len(groups))))]
    for case, drivers in cases:
        if case == "reverse":
            net.append("alter Vmode = 1")
        net.extend(
            [
                f"tran {rise_ps/240:g}p {stop}p 0 {rise_ps/240:g}p",
                f"let {case}_end = vecmax(time)*1e12",
                f"print {case}_end",
            ]
        )
        for j in range(len(groups)):
            if j in drivers:
                continue
            i = j * 2
            for side, nodes in [("a", [f"a{k}" for k in range(n)]), ("b", prev)]:
                k = f"{case}_{side}{j}"
                net.extend([f"let {k} = vecmax(abs(v({nodes[i]})-v({nodes[i+1]})))*1000", f"print {k}"])
    net.extend(["quit", ".endc", ".end"])
    return "\n".join(net) + "\n", terms, stop
