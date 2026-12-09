"""回读核对：EDA 导出的 JLCEDA 网表与设计规格逐脚比对。

按连通关系核对：规格中每个网络的引脚，必须恰好落在同一个实际网络里，且该实际网络不多不少正好是这些引脚。
网络名只对 named 中的网络核对（电源 / 地符号与网络标签决定名字）；只用导线连接的局部网络由编辑器自动命名，
不比较名字。
"""
from __future__ import annotations

from collections import Counter

from ..design.spec import DesignSpec


def netlist_pins(netlist: dict) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """返回 ({位号: {引脚号: 网络}}, {位号: C 编号})。兼容 2.0.0（pinInfoMap）与旧格式（pins）。"""
    pins, parts = {}, {}
    for comp in (netlist.get("components") or {}).values():
        props = comp.get("props") or {}
        ref = props.get("Designator")
        if not ref:
            continue
        if comp.get("pinInfoMap"):
            pins[ref] = {str(p.get("number")): p.get("net") or "" for p in comp["pinInfoMap"].values()}
        else:
            pins[ref] = {str(k): v or "" for k, v in (comp.get("pins") or {}).items()}
        parts[ref] = props.get("Supplier Part")
    return pins, parts


def verify_netlist(netlist: dict, spec: DesignSpec, named: set[str] | None = None) -> dict:
    counts = Counter((comp.get("props") or {}).get("Designator")
                     for comp in (netlist.get("components") or {}).values())
    duplicate_parts = [{"ref": ref, "count": counts[ref]} for ref in sorted(ref for ref in counts if ref and counts[ref] > 1)]
    actual, part_ids = netlist_pins(netlist)
    named = set(spec.nets) if named is None else named
    members: dict[str, set[str]] = {}
    for ref, ps in actual.items():
        for pin, net in ps.items():
            if net:
                members.setdefault(net, set()).add(f"{ref}.{pin}")
    want_pins = {e for es in spec.nets.values() for e in es}
    mismatch, missing, split, merged, wrong_name = [], [], [], [], []
    for net, ends in spec.nets.items():
        got = {e: actual.get(e.split(".")[0], {}).get(e.split(".", 1)[1]) for e in ends}
        miss = [e for e, n in got.items() if not n]
        missing += [{"pin": e, "want": net} for e in miss]
        nets = {n for n in got.values() if n}
        if len(nets) > 1:
            split.append({"net": net, "actualNets": sorted(nets)})
        elif len(nets) == 1:
            a = nets.pop()
            extra = sorted(members[a] - set(ends))
            if extra:
                merged.append({"net": net, "actual": a, "extraPins": extra})
            if net in named and a.upper() != net.upper():
                wrong_name.append({"net": net, "actual": a})
    unexpected = [{"pin": f"{r}.{p}", "got": n} for r, ps in actual.items() for p, n in ps.items()
                  if n and f"{r}.{p}" not in want_pins]
    wrong_part = [{"ref": p.ref, "want": p.lcsc, "got": part_ids.get(p.ref)}
                  for p in spec.parts if part_ids.get(p.ref) != p.lcsc]
    for s in split:
        mismatch.append({"net": s["net"], "problem": "同一网络的引脚分散在多个实际网络", "detail": s["actualNets"]})
    for m in merged:
        mismatch.append({"net": m["net"], "problem": "与其他引脚连在一起", "detail": m["extraPins"]})
    for w in wrong_name:
        mismatch.append({"net": w["net"], "problem": "网络名不符", "detail": w["actual"]})
    expected_refs = {p.ref for p in spec.parts}
    unexpected_parts = [{"ref": ref, "got": part_ids[ref]} for ref in sorted(actual.keys() - expected_refs)]
    total = len(want_pins)
    bad_pins = {e for item in mismatch for e in spec.nets[item["net"]]} | {e["pin"] for e in missing}
    return {
        "ok": not (mismatch or missing or unexpected or wrong_part or unexpected_parts or duplicate_parts),
        "connections": total, "matched": total - len(bad_pins),
        "mismatch": mismatch, "missing": missing, "unexpected": unexpected, "wrongPart": wrong_part,
        "unexpectedParts": unexpected_parts, "duplicateParts": duplicate_parts,
        "namedNets": sorted(named),
    }
