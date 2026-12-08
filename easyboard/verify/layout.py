"""布局核对：器件是否在板框内，去耦电容离所服务芯片多远；以及 DRC 结果汇总。"""
from __future__ import annotations

import math
from collections import Counter

from ..design.spec import DesignSpec

MIL_TO_MM = 0.0254
GROUND_NAMES = {"GND", "AGND", "DGND", "PGND", "VSS"}


def check_layout(components: list[dict], board_mil: tuple[float, float], spec: DesignSpec,
                 decap_limit_mm: float = 5.0) -> dict:
    w, h = board_mil
    by_ref = {c["ref"]: c for c in components}
    outside = [c["ref"] for c in components if not (0 <= c["x"] <= w and 0 <= c["y"] <= h)]

    pins = spec.pins_by_ref()
    # 去耦电容：两脚电容，一脚接地、另一脚接电源网络；服务对象取同一电源网络上引脚最多的器件
    decaps = []
    for ref, p in pins.items():
        nets = set(p.values())
        if not ref.startswith("C") or len(p) != 2 or not (nets & GROUND_NAMES):
            continue
        power = next(iter(nets - GROUND_NAMES), None)
        if not power:
            continue
        owners = Counter(r for r, pp in pins.items() if r != ref and not r.startswith("C")
                         for n in pp.values() if n == power)
        if not owners or ref not in by_ref:
            continue
        ic = owners.most_common(1)[0][0]
        if ic not in by_ref:
            continue
        d = math.hypot(by_ref[ref]["x"] - by_ref[ic]["x"], by_ref[ref]["y"] - by_ref[ic]["y"]) * MIL_TO_MM
        decaps.append({"cap": ref, "ic": ic, "net": power, "centerDistanceMm": round(d, 1), "ok": d <= decap_limit_mm})
    return {
        "ok": not outside,
        "outsideBoard": outside,
        "decoupling": decaps,
        "decouplingOk": all(x["ok"] for x in decaps),
        "decapLimitMm": decap_limit_mm,
    }


def summarize_sch_drc(drc) -> dict:
    if not isinstance(drc, list):
        return {"raw": drc}
    # 按涉及的图元计数：编辑器把同一规则的全部悬空引脚放在一条里（primitives 为引脚列表），按条数计会把 19 个悬空引脚显示成 1
    c = Counter()
    for e in drc:
        c[f"{e.get('type')}:{e.get('rule')}"] += len(e.get("primitives") or [1])
    return {"items": sum(len(e.get("primitives") or [1]) for e in drc), "byTypeRule": dict(c),
            "errors": sum(1 for e in drc if e.get("type") in ("error", "fatalError"))}


def summarize_pcb_drc(drc) -> dict:
    """PCB DRC 明细是分组树，顶层是错误类别。"""
    def count(node):
        if isinstance(node, dict):
            return 1 if "errorType" in node else sum(count(x) for x in node.get("list", []))
        return sum(count(x) for x in node) if isinstance(node, list) else 0
    if not isinstance(drc, list):
        return {"raw": drc}
    return {"byCategory": {g.get("name"): count(g) for g in drc}}
