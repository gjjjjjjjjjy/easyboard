"""泪滴：直连走线进入焊盘处、以及先细后粗的过渡处，加一块同网络的实心铜（编辑器没有泪滴接口，用 FILL 做）。单位 mil。

用户确定（2026-12-07）：「先细后粗加泪滴」。作用：焊盘与细线、细线与粗线的交界处不再是直角突变，减少应力集中与蚀刻断线，
电流不在交界处挤到最窄处。
  · 焊盘入口：从焊盘边沿（底宽取焊盘在垂直方向的宽度，最多 TD_BASE × 线宽）渐变到线宽，沿走线长 TD_LEN × 线宽。
  · 先细后粗：在细线一侧，沿细线方向长 TD_LEN × 粗线宽，从细线宽渐变到粗线宽，接到粗线的起点。
  · 什么时候加：见 clearance.teardrop_wanted（高速 / 差分不加；通孔焊盘加；贴片焊盘线宽 < 0.6 × 焊盘宽才加；粗细差 ≥ 2 mil 才加过渡）。
  · 每个泪滴的四条边都过间距检查（与 direct_route 同一套障碍物与间距），放不下就不加——紧的地方正是收窄的原因。
  · 闭环：编辑器里 DRC 若仍报与某个泪滴有关的违规，pcb_route 删掉该泪滴后重查（见 eda/js/pcb_route.js），报告里写明删了几个。
只给本程序的直连走线加，引擎布的线不加。同样的走线得到同样的泪滴。
"""
from __future__ import annotations

import math

TD_LEN = 2.0       # 泪滴长度 = 线宽 × TD_LEN
TD_BASE = 2.0      # 焊盘一侧底宽上限 = 线宽 × TD_BASE


def _unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1e-9 else None


def _ray_exit(box, p, u) -> float:
    """从盒内点 p 沿 u 走到盒边的距离。"""
    ts = []
    for k, (lo, hi) in enumerate(((box[0], box[2]), (box[1], box[3]))):
        if abs(u[k]) > 1e-9:
            ts.append(((hi if u[k] > 0 else lo) - p[k]) / u[k])
    return max(0.0, min(ts)) if ts else 0.0


def _poly(p, u, t0, h0, t1, h1):
    v = (-u[1], u[0])
    a0 = (p[0] + u[0] * t0, p[1] + u[1] * t0)
    a1 = (p[0] + u[0] * t1, p[1] + u[1] * t1)
    return [(round(a0[0] + v[0] * h0, 3), round(a0[1] + v[1] * h0, 3)), (round(a1[0] + v[0] * h1, 3), round(a1[1] + v[1] * h1, 3)),
            (round(a1[0] - v[0] * h1, 3), round(a1[1] - v[1] * h1, 3)), (round(a0[0] - v[0] * h0, 3), round(a0[1] - v[1] * h0, 3))]


def _fits(obs, net: str, poly: list) -> bool:
    return all(obs.clear(net, [poly[i], poly[(i + 1) % len(poly)]], 0.2) is None for i in range(len(poly)))


def plan_teardrops(tracks: list[dict], pads: dict, obs) -> dict:
    """tracks：直连走线（含先细后粗的分段）；obs：direct_route.Obstacles（含全部焊盘、直连走线、过孔、槽孔）。
    什么时候加由 clearance.teardrop_wanted 决定（高速 / 差分不加，通孔焊盘加，贴片焊盘只在线宽明显窄于焊盘时加，粗细过渡加）；
    要加的再过间距检查，放不下就不加。返回 {items: [{net, layer, poly, kind, reason}], skipped: {原因: 个数}}。"""
    from .clearance import teardrop_wanted
    from .direct_route import pad_box
    out = []
    skipped: dict[str, int] = {}

    def skip(why: str) -> None:
        skipped[why] = skipped.get(why, 0) + 1
    top_pads = [(pad_box(p), p) for c in pads.values() for p in c["pads"]]
    for t in tracks:
        if t.get("layer", 1) != 1 or len(t["points"]) < 2:
            continue
        w, net = t["width"], t["net"]
        hw = w / 2
        pts = [tuple(q) for q in t["points"]]
        for end, nxt in ((pts[0], pts[1]), (pts[-1], pts[-2])):
            u = _unit(end, nxt)
            if not u:
                continue
            pad = next((p for b, p in top_pads if p["net"] == net and b[0] - 0.01 <= end[0] <= b[2] + 0.01 and b[1] - 0.01 <= end[1] <= b[3] + 0.01), None)
            if not pad:
                continue
            box = pad_box(pad)
            t_edge = _ray_exit(box, end, u)
            perp = _ray_exit(box, end, (-u[1], u[0]))
            want, why = teardrop_wanted(net, w, pad, 2 * perp)
            if not want:
                skip(why)
                continue
            hb = min(perp, TD_BASE * hw)
            seg_len = math.dist(end, nxt)
            t1 = min(t_edge + TD_LEN * w, seg_len - 0.5)
            if hb <= hw + 1.0 or t1 <= t_edge + 1.0:
                continue
            poly = _poly(end, u, max(t_edge - 1.0, 0.0), hb, t1, hw)
            if _fits(obs, net, poly):
                out.append({"net": net, "layer": 1, "poly": [list(q) for q in poly], "kind": "焊盘入口", "reason": why})
            else:
                skip("放不下（会碰其他网络铜）")
    # 先细后粗的过渡：同一连接相邻两段，宽度不同、首尾相接
    by_conn: dict[tuple, list[dict]] = {}
    for t in tracks:
        if t.get("layer", 1) == 1:
            by_conn.setdefault((t["net"], t["from"], t["to"]), []).append(t)
    for (net, _, _), seq in by_conn.items():
        for a, b in zip(seq, seq[1:]):
            if abs(a["width"] - b["width"]) < 1.0 or tuple(a["points"][-1]) != tuple(b["points"][0]):
                continue
            j = tuple(a["points"][-1])
            want, why = teardrop_wanted(net, abs(a["width"] - b["width"]), None, None, kind="neck")
            if not want:
                skip(why)
                continue
            narrow, wide = (a, b) if a["width"] < b["width"] else (b, a)
            # 沿细线方向从交界点往回
            other = tuple(narrow["points"][-2]) if narrow is a else tuple(narrow["points"][1])
            u = _unit(j, other)
            if not u:
                continue
            L = min(TD_LEN * wide["width"], math.dist(j, other) - 0.5)
            if L <= 1.0:
                continue
            poly = _poly(j, u, 0.0, wide["width"] / 2, L, narrow["width"] / 2)
            if _fits(obs, net, poly):
                out.append({"net": net, "layer": 1, "poly": [list(q) for q in poly], "kind": "先细后粗", "reason": why})
            else:
                skip("放不下（会碰其他网络铜）")
    return {"items": out, "skipped": skipped}
