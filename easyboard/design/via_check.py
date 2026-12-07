"""过孔压焊盘（盘中孔）核对：过孔的孔环与贴片焊盘重叠，回流焊时焊锡会顺孔流走，造成少锡、虚焊、空洞（DFM-03）。

编辑器的 DRC 不一定报：同网络的过孔打进贴片焊盘时 DRC 为 0（4.1.126 实测，见 design.md 第 12 节），异网络的才报。
所以由程序自己核对，不看网络：任何网络的过孔，只要孔环（外径）与非通孔焊盘的铜重叠就记一条。

不算问题、单独计数的：布线后过孔步骤（design/stitching.py，V3）有意打在散热焊盘里的地过孔——
过孔与焊盘同网络、焊盘是该器件的散热焊盘（stitching.thermal_pad 的判定）。这些下单时要选塞孔或盖油（DFM-03）。

焊盘按外接矩形（含 90° 旋转）计算：圆形与椭圆焊盘四角、多边形焊盘（外接框）会偏严；通孔焊盘不参与。单位 mil，
pads 与 vias 须在同一坐标系。
"""
from __future__ import annotations

import math

from .ground import _pad_box
from .stitching import thermal_pad

DEFAULT_VIA_DIA = 0.6 / 0.0254


def _box_dist(x: float, y: float, b) -> float:
    return math.hypot(max(b[0] - x, 0, x - b[2]), max(b[1] - y, 0, y - b[3]))


def via_in_pad(pads: dict, vias: list[dict]) -> dict:
    """pads：位号 → {pads: [{num, x, y, w, h, rot, net, tht}]}；vias：[{net, x, y, d}]。
    返回 {"vias", "smdPads", "overlaps": [...], "thermal": [...]}：overlaps 为需要处理的，thermal 为有意打在散热焊盘里的。"""
    smd = []   # (外接框, "U1.5", 焊盘网络, 该器件的散热焊盘编号)
    for ref, c in pads.items():
        hot = thermal_pad(c)
        hot_num = hot[0]["num"] if hot else None
        for p in c["pads"]:
            if p.get("tht") or not p.get("w") or not p.get("h"):
                continue
            smd.append((_pad_box(p), f"{ref}.{p['num']}", p.get("net") or "", hot_num is not None and p["num"] == hot_num))
    overlaps, thermal = [], []
    for v in vias:
        r = (v.get("d") or DEFAULT_VIA_DIA) / 2
        for box, name, net, is_thermal in smd:
            if _box_dist(v["x"], v["y"], box) >= r:
                continue
            same = bool(net) and net == (v.get("net") or "")
            rec = {"pad": name, "padNet": net, "viaNet": v.get("net") or "", "x": round(v["x"], 1), "y": round(v["y"], 1), "sameNet": same}
            (thermal if is_thermal and same else overlaps).append(rec)
    key = lambda r: (r["pad"], r["x"], r["y"])
    return {"vias": len(vias), "smdPads": len(smd), "overlaps": sorted(overlaps, key=key), "thermal": sorted(thermal, key=key)}


def summarize(res: dict) -> str:
    n, t = len(res["overlaps"]), len(res["thermal"])
    head = f"过孔 {res['vias']} 个" + (f"，其中 {t} 个有意打在散热焊盘内（下单选塞孔或盖油，DFM-03）" if t else "")
    if not n:
        return head + "；没有过孔压在其他贴片焊盘上"
    pads = sorted({o["pad"] for o in res["overlaps"]})
    return head + f"；⚠ {n} 个过孔压在贴片焊盘上（{'、'.join(pads[:6])}{'…' if len(pads) > 6 else ''}）：焊锡会顺孔流走，需挪出焊盘或下单选塞孔 [DFM-03]"


def lint_items(res: dict, code: str = "R40") -> list[dict]:
    """转成发版核对的条目格式。"""
    out = []
    if res["overlaps"]:
        shown = "；".join(f"{o['pad']}（焊盘 {o['padNet'] or '无网络'}，过孔 {o['viaNet'] or '无网络'}，({o['x']:g}, {o['y']:g}) mil）" for o in res["overlaps"][:8])
        out.append({"level": "warn", "code": code,
                    "message": f"{len(res['overlaps'])} 个过孔压在贴片焊盘上：{shown}"
                               + ("…" if len(res["overlaps"]) > 8 else "") + "。回流焊时焊锡顺孔流走，少锡、虚焊 [DFM-03]；挪到焊盘外用短线连接，或在下单页选择过孔塞孔 / 盖油"})
    if res["thermal"]:
        out.append({"level": "info", "code": code,
                    "message": f"{len(res['thermal'])} 个过孔有意打在散热焊盘内（{'、'.join(sorted({o['pad'] for o in res['thermal']}))}）：下单时选塞孔或盖油 [DFM-03]"})
    return out
