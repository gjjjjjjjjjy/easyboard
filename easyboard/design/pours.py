"""铺铜：主地平面、局部电源铺铜与其他地域。单位 mil。

- 主地：底层整板铺铜，作为完整地平面（贴片地焊盘经过孔接入，见 design/ground.py）；顶层空余处也铺地（优先级最低），
  布线后再按网格打地缝合过孔把两层地连起来（design/stitching.py）。
- 电源：只在需要时铺，而且只铺局部（design/power.py 的 E1 散热 / E2 大电流 / E3 规格指定）；其余电源网络按线宽规则走线。
  局部电源铜皮先建（优先级高），同层地后建，绕开电源铜皮。
- 其他地域（如 AGND）：底层按其焊盘范围单独划区，并提示与主地单点相连。
优先级数值小的先建（编辑器按同层创建顺序排优先级）。
历史：2026-12-06 前多路电源时把顶层整块按电源域二分，用户认为电源分区过大，改为局部铺铜。
"""
from __future__ import annotations


TOP, BOTTOM = 1, 2
MIN_DOMAIN_PADS = 3


def pad_face(pad):
    """EDA 贴片层 1/2，贯通焊盘 12。离线顶装封装可省略 layer。"""
    if pad.get("tht"):
        return 12
    layer = pad.get("layer", TOP)
    if layer in (TOP, BOTTOM, 12):
        return layer
    raise ValueError(f"电源焊盘的铜层 {layer} 无法对应到贴片面或通孔，需核对封装")


def _region(pads: dict, net: str, board_mil: tuple[float, float], margin: float, inset: float) -> list[float] | None:
    pts = [(p["x"], p["y"], max(p["w"], p["h"]) / 2) for c in pads.values() for p in c["pads"] if p["net"] == net]
    if not pts:
        return None
    x0 = max(inset, min(x - r for x, _, r in pts) - margin)
    y0 = max(inset, min(y - r for _, y, r in pts) - margin)
    x1 = min(board_mil[0] - inset, max(x + r for x, _, r in pts) + margin)
    y1 = min(board_mil[1] - inset, max(y + r for _, y, r in pts) + margin)
    return [round(v, 1) for v in (x0, y0, x1, y1)]


def plan_pours(props: dict[str, dict], pads: dict, board_mil: tuple[float, float], main_ground: str | None,
               regions: list[dict] | None = None, margin: float = 40, inset: float = 12,
               reference_layers: tuple[int, ...] = (), outer_ground: bool = True) -> dict:
    """regions：design/power.plan_power_regions 的结果（局部电源铺铜）。"""
    w, h = board_mil
    full = [inset, inset, w - inset, h - inset]
    pours, notes, out_regions = [], [], {}
    for i, reg in enumerate(sorted(regions or [], key=lambda r: (r["net"], r["rect"]))):
        rr, layer = reg["rect"], reg["layer"]
        inside = [f"{ref}.{p['num']}" for ref, c in pads.items() for p in c["pads"]
                  if p["net"] == reg["net"] and pad_face(p) in (layer, 12) and rr[0] <= p["x"] <= rr[2] and rr[1] <= p["y"] <= rr[3]]
        outside = [f"{ref}.{p['num']}" for ref, c in pads.items() for p in c["pads"]
                   if p["net"] == reg["net"] and
                   (pad_face(p) not in (layer, 12) or f"{ref}.{p['num']}" not in inside)]
        record = {"rect": rr, "layer": layer, "rule": reg["rule"], "reason": reg["reason"], "areaMm2": reg.get("areaMm2Actual"),
                                   "padsInside": inside, "padsOutside": outside}
        net = reg["net"]
        missing = [f"{r}.{num}" for r,num in reg.get("anchor", [])
                   if num is not None and f"{r}.{num}" not in inside]
        if missing:
            record["excludedAnchors"] = missing
            notes.append(f"{net} 局部铺铜分界未覆盖指定锚点 {missing}，核对功能分组与相邻电源区")
        if net in out_regions:
            previous = out_regions[net]
            if "groups" not in previous:
                out_regions[net] = {"groups": [previous]}
            out_regions[net]["groups"].append(record)
        else:
            out_regions[net] = record
        pours.append({"net": reg["net"], "layer": layer, "rect": rr, "priority": 1 + i,
                      "role": f"局部电源铜皮 {reg['net']}（{reg['rule']}：{reg['reason']}）"})
        side = "顶" if layer == TOP else "底"
        note = f"{net} {side}层局部铺铜约 {reg['areaMm2Actual']} mm²（{reg['reason']}）"
        if outside:
            note += f"；区域外或异面焊盘 {outside} 走线连接"
        notes.append(note)
    ground_priority = max(9, len(pours) + 1)
    if main_ground:
        if outer_ground:
            pours.append({"net": main_ground, "layer": BOTTOM, "rect": full, "priority": ground_priority, "role": "主地平面（底层整板）"})
            pours.append({"net": main_ground, "layer": TOP, "rect": full, "priority": ground_priority, "role": "顶层空余处铺地"})
        else:
            notes.append("差分线使用外层非共面微带，主地整板覆铜位于内层")
        for layer in reference_layers:
            pours.append({"net": main_ground, "layer": layer, "rect": full, "priority": ground_priority, "role": "内层整板参考地"})
    for net, p in props.items():
        if p["kind"] == "ground" and net != main_ground:
            r = _region(pads, net, board_mil, margin, inset)
            if r:
                pours.append({"net": net, "layer": BOTTOM, "rect": r, "priority": 1, "role": f"独立地域（{p.get('domain') or '分区'}）"})
                notes.append(f"{net} 与 {main_ground} 分区铺铜，按隔离要求和原理图核对回流边界与连接点")
    if not regions:
        if reference_layers:
            notes.append("未规划局部电源铜。按入口、变换器和支路核对 pourGroups 或走线承载及压降")
        else:
            notes.append("没有电源需要铺铜（无散热、无 ≥ 1 A 大电流、规格未指定），电源全部走线")
    return {"pours": pours, "regions": out_regions, "notes": notes, "splitPower": False, "domains": {}}
