"""电源铺铜策略：是否铺、怎么铺。单位 mil（面积 mm²）。

用户确定（2026-12-06）：电源分区不做成大块；AMS1117 这类小电流稳压器一般不需要大面积铺铜，要按策略判断。

是否铺（按顺序判断，先满足的为准）：
  0 总开关 pcb.power.pour（或命令行 --power-pour）：auto（默认，按下面规则）/ off（电源一律走线，只报告散热估算）。
  1 规格逐网指定：netProps.<网>.pour 为 true / false 时照办。
  2 E2 大电流：网络电流 ≥ 1 A（按 1 mm/A 需 ≥ 1 mm 线宽，走线不便）→ 沿该网络焊盘范围铺。
  3 E1 散热（线性稳压器）：功耗 P = (Vin − Vout) × I，I 取持续电流 netProps.typicalMa（缺省用 currentMa，偏保守）。
    只用最小焊盘时结温 Tj = Ta + P × θ（SOT-223 最小焊盘 136 °C/W；SOT-23 类 250 °C/W，见下）；Ta 默认 25 °C（桌面、敞开放置），结温上限默认 100 °C
    （常见上限 125 °C 留 25 °C 余量），均可在 pcb.power 中改（如装进外壳写 ambientC: 40）。Tj 不超过上限 → 不铺，电源走线。
怎么铺（E1 超限时，按所需铜皮面积分三档）：
  · ≤ 100 mm²：散热片加铜——只在散热片背离其他引脚的一侧加一块铜（宽度为散热片宽 + 两侧各 0.5 mm）。
  · 100–645 mm²：局部铺铜——同样从散热片一侧起铺，加宽到散热片宽 + 两侧各 2 mm。
  · > 645 mm²（约 1 in²）：只铺 645 mm² 并提示换更大封装或改开关稳压器。
  所需面积按 TI LM1117 手册（SNOS412Q）的 SOT-223 数据插值（1 oz，散热片焊在顶层铜上）：8 mm² → 136、43 → 123、194 → 84、
  342 → 75、490 → 69、645 mm² → 66 °C/W（知识库 THM-03）。
  封装按器件编号从常用器件表 / 稳压器表取：SOT-23 类没有散热片，加铜改善有限且缺少可靠数据，只按最小焊盘 250 °C/W 估算
  （经验值；TI SNVA419 的 JEDEC 板约 180 °C/W，小板最小焊盘更高），超限时不铺铜，建议换 SOT-223 封装或改用降压；
  查不到封装的按 SOT-223 数据估算并注明。
  开关稳压器（引脚网络上有位号 L + 数字的电感）不按此估算。不同电源的铜皮重叠时在两者焊盘之间切开、留 10 mil。
"""
from __future__ import annotations

import math
import re

from .sch_layout import is_ground, is_power
from .netclass import net_kind, POUR_CURRENT_MA
from .pours import TOP, pad_face
from .spec import DesignSpec

MM = 1 / 0.0254
T_AMBIENT = 25.0
T_J_LIMIT = 100.0
SMALL_PATCH_MM2 = 100.0
THETA_SOT223 = [(8, 136.0), (43, 123.0), (194, 84.0), (342, 75.0), (490, 69.0), (645, 66.0)]   # (铜皮 mm², θJA °C/W)，TI LM1117
THETA_SOT23 = 250.0   # SOT-23 / SOT-23-5 / SOT-25 / SC-70 最小焊盘估算（经验值）
MAX_THERMAL_MM2 = 645.0
CURRENT_POUR_MA = POUR_CURRENT_MA
CURRENT_MARGIN = 1.0 * MM
from .clearance import POWER_PATCH_GAP as GAP   # 不同电源铜皮之间（统一取自 clearance.py）


def voltage_of(net: str, props: dict) -> float | None:
    """网络电压：netProps.voltageV 优先，否则从名字解析（5V、3V3、+12V、VCC_1V8、5V0）。"""
    v = (props.get(net) or {}).get("voltageV")
    if v:
        return float(v)
    m = re.search(r"(\d+)V(\d*)", net.upper())
    return float(f"{m.group(1)}.{m.group(2) or 0}") if m else None


def theta_to_area(theta: float) -> float | None:
    """所需热阻 → 所需铜皮面积（mm²），在 SOT-223 数据点之间按 log(面积) 线性插值。"""
    pts = THETA_SOT223
    if theta >= pts[0][1]:
        return pts[0][0]
    for (a0, t0), (a1, t1) in zip(pts, pts[1:]):
        if t1 <= theta <= t0:
            f = (t0 - theta) / (t0 - t1)
            return math.exp(math.log(a0) + f * (math.log(a1) - math.log(a0)))
    return None  # 比 645 mm² 还需要更低的热阻


def package_family(lcsc: str | None, footprint: str | None = None) -> tuple[str | None, str]:
    """实板按所用封装分类。只有料号的离线设计按常用器件表分类。"""
    if footprint:
        fp = footprint
    else:
        from ..library import parts
        fp = next((p["package"] for p in parts() if p["lcsc"] == lcsc), "")
    up = fp.upper().replace(" ", "")
    if re.match(r"SOT-?223(?!\d)", up):
        return "SOT-223", fp
    if re.match(r"(?:SOT-?2[356]|SC-?70)(?!\d)", up):
        return "SOT-23", fp
    return None, fp


def _box(p: dict) -> tuple:
    w, h = (p["w"], p["h"]) if round((p.get("rot") or 0) / 90) % 2 == 0 else (p["h"], p["w"])
    return p["x"] - w / 2, p["y"] - h / 2, p["x"] + w / 2, p["y"] + h / 2


def power_needs(spec: DesignSpec, props: dict, pads: dict) -> dict:
    """返回 {needs: [{net, reason, rule, anchor, areaMm2?}], thermal: [...], notes: [...]}。
    props 以 PCB 网络名为键（含 specNet）；pads 为板上焊盘（绝对坐标）。"""
    pins = spec.pins_by_ref()
    spec_props = spec.net_props
    cfg = {"pour": "auto", "ambientC": T_AMBIENT, "tjLimitC": T_J_LIMIT, **(spec.power or {})}
    ta, tj_limit, mode = float(cfg["ambientC"]), float(cfg["tjLimitC"]), str(cfg["pour"])
    needs, thermal, notes = [], [], []
    if mode == "off":
        notes.append("电源铺铜总开关为 off：电源一律走线，下面只报告散热估算")
    banned = {n for n, g in spec_props.items() if g.get("pour") is False}
    by_spec = {p.get("specNet") or n: n for n, p in props.items()}
    for ref, reg in sorted(power_tree(spec)["regulators"].items()):
        if ref not in pads:
            continue
        if reg.get("kind") in {"buck", "buckBoost"}:
            notes.append(f"{ref} 为开关稳压器，散热需按开关损耗和导通损耗计算")
            continue
        vin_net, vout_net = reg["in"], reg["out"]
        volts = {n: voltage_of(n, spec_props) for n in (vin_net, vout_net)}
        g_out = spec_props.get(vout_net) or {}
        iout = float(g_out.get("typicalMa") or g_out.get("currentMa") or 0)
        basis = "持续电流" if g_out.get("typicalMa") else "设计电流（未写 typicalMa，偏保守）"
        p_w = (volts[vin_net] - volts[vout_net]) * iout / 1000
        rec = {"ref": ref, "vin": volts[vin_net], "vout": volts[vout_net], "ioutMa": iout, "currentBasis": basis,
               "powerW": round(p_w, 3), "ambientC": ta, "tjLimitC": tj_limit}
        if not iout:
            notes.append(f"{ref}：输出 {vout_net} 未写电流，未做散热估算")
            continue
        theta_need = (tj_limit - ta) / p_w if p_w > 0 else math.inf
        rec["thetaNeed"] = round(theta_need, 1)
        fam, fp = package_family(next(q.lcsc for q in spec.parts if q.ref == ref), pads[ref].get("footprintName"))
        rec["package"] = fp or "未知"
        if fam == "SOT-23":
            tj_min = ta + p_w * THETA_SOT23
            rec.update(tjMinimalPad=round(tj_min, 1), pour=False, thetaEstimate=THETA_SOT23)
            head = (f"{ref}（{fp}）功耗 {p_w:.2f} W（{volts[vin_net]:g}→{volts[vout_net]:g} V，{basis} {iout:.0f} mA，环境 {ta:g} °C）："
                    f"按封装类别粗估 {THETA_SOT23:g} °C/W，结温约 {tj_min:.0f} °C，需按本料号手册和实铺复核")
            notes.append(f"{head}，不超过 {tj_limit:g} °C，电源走线" if tj_min <= tj_limit else
                         f"{head}，超过 {tj_limit:g} °C；SOT-23 类没有散热片，加铜改善有限，换 SOT-223 封装的稳压器或改用降压"
                         "（easyboard circuit power 给出候选）")
            thermal.append(rec)
            continue
        if fam is None:
            rec.update(pour=False, thermalReview="缺对应封装热阻")
            thermal.append(rec)
            notes.append(f"{ref}（{rec['package']}）功耗 {p_w:.3f} W，缺对应封装热阻，结温待核。"
                         f"按手册和实铺验证 θJA ≤ {theta_need:g} °C/W")
            continue
        tab = max((q for q in pads[ref]["pads"] if q["net"] == by_spec.get(vout_net, vout_net)),
                  key=lambda q: (_box(q)[2] - _box(q)[0]) * (_box(q)[3] - _box(q)[1]), default=None)
        area = theta_to_area(theta_need)
        tj_min = ta + p_w * THETA_SOT223[0][1]
        rec["tjMinimalPad"] = round(tj_min, 1)
        head = f"{ref}（{fp or '封装未知'}）功耗 {p_w:.2f} W（{volts[vin_net]:g}→{volts[vout_net]:g} V，{basis} {iout:.0f} mA，环境 {ta:g} °C）：最小焊盘时结温约 {tj_min:.0f} °C"
        out_net = by_spec.get(vout_net, vout_net)
        if area is not None and area <= THETA_SOT223[0][0] + 1e-9:
            rec["pour"] = False
            notes.append(f"{head}，不超过 {tj_limit:g} °C，不需要散热铺铜，电源走线")
        elif mode == "off" or out_net in banned or vout_net in banned:
            rec["pour"] = False
            notes.append(f"{head}，超过 {tj_limit:g} °C，但铺铜已关闭；建议降低电流、改开关稳压或打开铺铜")
        else:
            capped = area is None or area > MAX_THERMAL_MM2
            area = MAX_THERMAL_MM2 if capped else area
            rec.update(pour=True, areaMm2=round(area))
            theta_got = min(t for a, t in THETA_SOT223 if a <= area) if area >= THETA_SOT223[0][0] else THETA_SOT223[0][1]
            tier = "散热片加铜" if area <= SMALL_PATCH_MM2 else "局部铺铜"
            rec["tier"] = tier
            needs.append({"net": out_net, "rule": "E1", "anchor": [(ref, tab["num"])] if tab else [(ref, None)], "tier": tier,
                          "part": ref, "areaMm2": round(area),
                          "reason": f"散热：{ref} 功耗 {p_w:.2f} W，需热阻 ≤ {theta_need:.0f} °C/W，{tier}约 {area:.0f} mm²"})
            notes.append(f"{head}，超过 {tj_limit:g} °C，{tier}约 {area:.0f} mm²（散热片 {vout_net} 一侧）"
                         + ("；仍不够，建议换更大封装或改用开关稳压器" if capped else ""))
        thermal.append(rec)
    for n, p in sorted(props.items()):
        if p.get("kind") != "power":
            continue
        cur = float(p.get("currentMa") or 0)
        if mode == "off" or n in banned or (p.get("specNet") in banned):
            continue
        spec_net = p["specNet"] if p.get("specNet") else n
        settings = spec_props.get(spec_net,{})
        if "pourGroups" in settings:
            groups = settings["pourGroups"]
        elif "pourAnchors" in settings:
            groups = [settings["pourAnchors"]]
        else:
            groups = [[f"{r}.{q['num']}" for r,c in pads.items() for q in c["pads"] if q["net"]==n]]
        for group in groups:
            anchor = []
            for terminal in group:
                ref,num = terminal.split(".",1)
                if ref not in pads or not any(str(q["num"])==num and q["net"]==n for q in pads[ref]["pads"]):
                    raise ValueError(f"{spec_net} 局部铺铜锚点 {terminal} 与 PCB 网络 {n} 的实际焊盘不符")
                anchor.append((ref,num))
            if cur >= CURRENT_POUR_MA:
                needs.append({"net": n, "rule": "E2", "anchor": anchor,
                              "reason": f"大电流：{cur:.0f} mA ≥ {CURRENT_POUR_MA:.0f} mA"})
            elif settings.get("pour") or "pourAnchors" in settings or "pourGroups" in settings:
                needs.append({"net": n, "rule": "E3", "anchor": anchor, "reason": "规格指定铺铜"})
    return {"needs": needs, "thermal": thermal, "notes": notes,
            "rules": {"mode": mode, "ambientC": ta, "tjLimitC": tj_limit, "currentPourMa": CURRENT_POUR_MA,
                      "smallPatchMm2": SMALL_PATCH_MM2, "thetaTable": THETA_SOT223}}


def _surface_needs(needs, pads):
    """按实际装配面划分局部区域，跨面主干留给布线，贯通盘可在两面接入。"""
    for need in needs:
        contacts = [(ref, num, p) for ref, num in need["anchor"] if ref in pads
                    for p in pads[ref]["pads"] if num is None or str(p["num"]) == str(num)]
        faces = {pad_face(p) for _, _, p in contacts} - {12}
        # 仅贯通盘时沿用顶面规划，实铜按实际接入层复量。
        if contacts and not faces:
            faces.add(TOP)
        for layer in sorted(faces):
            on_layer = [(r, num, p) for r, num, p in contacts if pad_face(p) in (layer, 12)]
            anchor = list(dict.fromkeys((r, num) for r, num, _ in on_layer))
            yield {**need, "layer": layer, "anchor": anchor}, [_box(p) for _, _, p in on_layer]


def plan_power_regions(needs: list[dict], pads: dict, board_mil: tuple[float, float], inset: float = 12) -> list[dict]:
    """按焊盘所在面规划局部矩形区域：散热按面积围绕散热片外扩；大电流 / 指定按焊盘范围外扩 1 mm；重叠时在两者之间切开。"""
    w, h = board_mil
    regions = []
    for nd, boxes in _surface_needs(needs, pads):
        b = [min(x[0] for x in boxes), min(x[1] for x in boxes), max(x[2] for x in boxes), max(x[3] for x in boxes)]
        if nd["rule"] == "E1":
            # 从散热片背离该器件其他引脚的一侧加铜：宽度 = 散热片宽 + 两侧余量，长度按所需面积
            part = pads.get(nd.get("part"), {"pads": []})
            others = [q for q in part["pads"] if (nd["part"], q["num"]) not in [tuple(x) for x in nd["anchor"]]]
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            ox = sum(q["x"] for q in others) / len(others) if others else cx
            oy = sum(q["y"] for q in others) / len(others) if others else cy - 1
            along = 0 if abs(cx - ox) >= abs(cy - oy) else 1                     # 加铜方向所在的轴
            sign = 1 if (cx - ox, cy - oy)[along] >= 0 else -1
            side = (0.5 if nd.get("tier") == "散热片加铜" else 2.0) * MM
            r = list(b)
            r[1 - along] -= side
            r[1 - along + 2] += side
            width = r[1 - along + 2] - r[1 - along]
            length = max(b[along + 2] - b[along], nd["areaMm2"] * MM * MM / width)
            if sign > 0:
                r[along + 2] = b[along] + length
            else:
                r[along] = b[along + 2] - length
            r = [max(inset, r[0]), max(inset, r[1]), min(w - inset, r[2]), min(h - inset, r[3])]
        else:
            r = [max(inset, b[0] - CURRENT_MARGIN), max(inset, b[1] - CURRENT_MARGIN),
                 min(w - inset, b[2] + CURRENT_MARGIN), min(h - inset, b[3] + CURRENT_MARGIN)]
        regions.append({**nd, "rect": r, "core": b})
    # 异网分界由锚点外边界间的可用空隙决定。两条长度不同的平行母线可能在长轴上完全重合。
    for i, left in enumerate(regions):
        for right in regions[i+1:]:
            if left["layer"] != right["layer"] or left["net"] == right["net"]:
                continue
            def separation(a, b, axis):
                return max(a[axis] - b[axis+2], b[axis] - a[axis+2])
            if max(separation(left["rect"],right["rect"],ax) for ax in (0,1)) >= GAP:
                continue
            ca, cb = left["core"], right["core"]
            ax = max((0,1), key=lambda k: separation(ca,cb,k))
            lo, hi = sorted((left,right), key=lambda region: region["core"][ax] + region["core"][ax+2])
            mid = (lo["core"][ax+2] + hi["core"][ax]) / 2
            lo["rect"][ax+2] = min(lo["rect"][ax+2], math.floor((mid-GAP/2)*10)/10)
            hi["rect"][ax] = max(hi["rect"][ax], math.ceil((mid+GAP/2)*10)/10)
    for reg in regions:
        reg["rect"] = [round(v, 1) for v in reg["rect"]]
        if any(reg["rect"][i] >= reg["rect"][i+2] for i in (0,1)):
            raise ValueError(f"{reg['net']} 铺铜分界超出可用区域，调整锚点 {reg['anchor']} 的分组或排布")
        reg["areaMm2Actual"] = round((reg["rect"][2] - reg["rect"][0]) * (reg["rect"][3] - reg["rect"][1]) / MM / MM)
    return regions


# ---------------------------------------------------------------- 电源树：从电源侧开始设计 ----

def width_capacity_ma(width_mil: float, rise_c: float = 10, copper_oz: float = 1, external: bool = True) -> float:
    """线宽能承载的电流（mA）：取「1 mm/A 经验值」与「IPC-2221 / 1.5 余量」中较小者，与 netclass 的线宽规则互逆。
    外层 k = 0.048；内层（external=False）k = 0.024，铜厚按实际叠层（六层、八层板内层成品约 0.43 oz）。"""
    rule = width_mil * 0.0254 * 1000
    area = width_mil / 1.5 * 1.378 * copper_oz
    ipc = (0.048 if external else 0.024) * rise_c ** 0.44 * area ** 0.725 * 1000
    return min(rule, ipc)


# TI SLVSB28, p. 3. 两路同时使能的直流工况。70 mΩ 是额定结温范围最大值。
LOAD_SWITCH_MODELS = {
    # TPS22918 DBV, TI SLVSD76C §6.5: worst tabulated Ron over 1–5.5 V and −40 to 105 °C.
    "C131941": {"part": "TPS22918DBVR", "inputPins": ("1",), "channels": (("3", "6"),), "ronOhm": 0.116},
    # TPS2553-Q1, 表 6.5，DBV 封装 -40 至 125 °C 的最大值。
    "C130055": {"part": "TPS2553QDBVRQ1", "inputPins": ("1",), "channels": (("3", "6"),), "ronOhm": 0.135},
    "C473357": {"part": "TPS2561ADRCR", "inputPins": ("2", "3"), "channels": (("4", "9"), ("5", "8")), "ronOhm": 0.070},
}


def load_switches(spec: DesignSpec, pins: dict) -> tuple[dict, list]:
    devices, findings = {}, []
    for part in spec.parts:
        if part.lcsc not in LOAD_SWITCH_MODELS:
            continue
        model = LOAD_SWITCH_MODELS[part.lcsc]
        ps = pins.get(part.ref, {})
        inputs = {ps.get(k) for k in model["inputPins"]}
        device = devices[part.ref] = {"part": model["part"], "channels": []}
        if len(inputs) != 1 or None in inputs:
            findings.append({"level": "warn", "rail": part.ref, "message": f"{part.ref} 共用输入脚需要接到同一路电源，当前 {inputs}"})
            continue
        source, = inputs
        for ch, (en, out) in enumerate(model["channels"], 1):
            if out in ps:
                device["channels"].append({"channel": ch, "in": source, "out": ps[out], "enable": ps.get(en),
                                           "ronOhm": model["ronOhm"]})
    return devices, findings


def power_tree(spec: DesignSpec) -> dict:
    """电源树：每路电源的来源（连接器或稳压器）、负载、滤波电容、下游稳压器，以及电流预算检查。"""
    from .pcb_place import CONNECTOR_PREFIX
    pins = spec.pins_by_ref()
    sp = spec.net_props
    from ..dc_supply import BUCK_BOOST_DC
    buck_boost = {p.ref: p.lcsc for p in spec.parts if p.lcsc in BUCK_BOOST_DC}
    switching_nets = {pins[ref].get(pin) for ref, lcsc in buck_boost.items()
                      for pin in BUCK_BOOST_DC[lcsc]["switch"]}
    dc_exclusions = {net for net in switching_nets if sp.get(net, {}).get("switchingNode") is True}
    rails = sorted(n for n in spec.nets if n not in dc_exclusions and net_kind(n, sp) == "power")
    conn = lambda r: r.upper().startswith(CONNECTOR_PREFIX)
    decap = lambda r: not conn(r) and len(pins[r]) == 2 and any(is_ground(v) for v in pins[r].values()) and any(v in rails for v in pins[r].values())
    # 多个连接器都接某路电源时，输入型连接器（USB、J…）作来源，排针等其余连接器视为对外输出（负载）
    src_rank = lambda r: next((i for i, p in enumerate(("USB", "J", "CN", "CON", "P", "H")) if r.upper().startswith(p)), 9)
    block_of = {r: n for n, rs in spec.blocks for r in rs}
    switches, switch_findings = load_switches(spec, pins)
    regs = {}
    for ref, lcsc in buck_boost.items():
        device = BUCK_BOOST_DC[lcsc]
        v_in, v_out = device["vin"], device["vout"]
        ps = pins[ref]
        if ps.get(v_in) in rails and ps.get(v_out) in rails and ps[v_in] != ps[v_out]:
            regs[ref] = {"kind": "buckBoost", "in": ps[v_in], "out": ps[v_out],
                         "pinsIn": [v_in], "pinsOut": [v_out]}
    for ref, ps in pins.items():
        if ref in switches or ref in buck_boost:
            continue
        pn = sorted({v for v in ps.values() if v in rails})
        if len(pn) >= 2 and any(is_ground(v) for v in ps.values()) and not conn(ref):
            volts = {n: voltage_of(n, sp) for n in pn}
            if all(v is not None for v in volts.values()):
                output = min(pn, key=volts.get)
                if volts[output] == max(volts.values()):
                    continue
                if "source" in sp.get(output, {}) and sp[output]["source"] != ref:
                    continue
                named = [spec.pin_names.get(ref, {}).get(k) for k, v in ps.items() if v == output]
                if all(named) and all(name.upper() in {"VIO", "VDDIO", "VDD", "VDDA", "VCC", "VDDB"} for name in named):
                    continue
                regs[ref] = {"in": max(pn, key=volts.get), "out": min(pn, key=volts.get), "pinsIn": [k for k, v in ps.items() if v == max(pn, key=volts.get)],
                             "pinsOut": [k for k, v in ps.items() if v == min(pn, key=volts.get)]}
    # 降压芯片：输出经电感接到另一路电源（芯片引脚上只有输入电源）——芯片的某个引脚网络经两脚电感 L* 接到另一路电源即视为降压
    for ref, ps in pins.items():
        if ref in switches or ref in buck_boost or ref in regs or conn(ref) or len(ps) < 4 or not any(is_ground(v) for v in ps.values()):
            continue
        rin = [v for v in ps.values() if v in rails]
        for lref, lps in pins.items():
            if not re.match(r"^L\d", lref.upper()) or len(lps) != 2:
                continue
            a_, b_ = list(lps.values())
            for sw, outn in ((a_, b_), (b_, a_)):
                if sw in ps.values() and sw not in rails and outn in rails and rin and outn not in rin:
                    regs[ref] = {"in": rin[0], "out": outn, "pinsIn": [k for k, v in ps.items() if v == rin[0]], "pinsOut": [],
                                 "kind": "buck", "inductor": lref}
    out, checks = {}, switch_findings

    def upstream(n: str, depth: int = 0, seen: frozenset = frozenset()) -> list[str]:
        """沿串联的保险丝 F*、二极管 D*、磁珠 FB* 往上游找来源连接器（如 端子 → 保险丝 → 防反接二极管 → VIN）。"""
        if depth > 3:
            return []
        found = sorted((r for r in pins if conn(r) and n in pins[r].values()), key=lambda r: (src_rank(r), r))
        if found:
            return found[:1]
        for r, ps2 in pins.items():
            if r in seen or len(ps2) != 2 or not re.match(r"^(F|D|FB)\d", r.upper()) or n not in ps2.values():
                continue
            other = next((v for v in ps2.values() if v != n), None)
            if other and not is_ground(other):
                got = upstream(other, depth + 1, seen | {r})
                if got:
                    return got
        return []
    for n in rails:
        given = (sp.get(n) or {}).get("source")
        switch_sources = [r for r, dev in switches.items() if any(ch["out"] == n for ch in dev["channels"])]
        drivers = switch_sources + [ref for ref, reg in regs.items() if reg["out"] == n]
        if given:
            src = [given]
        elif drivers:
            src = drivers
        else:
            src = upstream(n)
        caps = sorted(r for r in pins if decap(r) and n in pins[r].values())
        feeds = sorted(r for r, g in regs.items() if g["in"] == n)
        loads = sorted(r for r, ps in pins.items() if n in ps.values() and r not in src and r not in caps and r not in feeds and r not in switches)
        g = sp.get(n) or {}
        out[n] = {"voltage": voltage_of(n, sp), "source": src, "regulatorsFed": feeds, "loads": loads, "caps": caps,
                  "currentMa": float(g.get("currentMa") or 0), "typicalMa": float(g.get("typicalMa") or 0)}
    for n, r in out.items():
        switch_outputs = {ch["out"] for dev in switches.values() for ch in dev["channels"] if ch["in"] == n}
        down = sum(out[k]["currentMa"] for k in switch_outputs if k in out)
        down += sum(out[regs[f]["out"]]["currentMa"] for f in r["regulatorsFed"] if regs[f]["out"] in out)
        if r["currentMa"] and r["currentMa"] < down:
            checks.append({"level": "warn", "rail": n, "message": f"{n} 设计电流 {r['currentMa']:.0f} mA 小于下游稳压器及负载开关的输出预算合计 {down:.0f} mA（线性稳压器输入电流 ≈ 输出电流）"})
        if not r["source"]:
            checks.append({"level": "warn", "rail": n, "message": f"{n} 找不到来源（连接器或稳压器输出）"})
    # 电源主干焊盘：每路电源的来源（连接器或稳压器输出脚）、它供电的稳压器输入脚、与来源或这些稳压器同一功能块的滤波电容
    trunk = set()
    on = lambda r, n: {(r, k) for k, v in pins[r].items() if v == n}
    for n, r in out.items():
        blocks = {block_of.get(x) for x in r["source"] + r["regulatorsFed"]} - {None}
        for x in r["source"] + r["regulatorsFed"]:
            trunk |= on(x, n)
        for c in r["caps"]:
            if block_of.get(c) in blocks:
                trunk |= on(c, n)
    for ref, device in switches.items():
        if device["channels"]:
            part = next(p for p in spec.parts if p.ref == ref)
            trunk.update((ref, k) for k in LOAD_SWITCH_MODELS[part.lcsc]["inputPins"])
    return {"rails": out, "regulators": regs, "loadSwitches": switches, "checks": checks, "trunk": sorted(trunk)}
