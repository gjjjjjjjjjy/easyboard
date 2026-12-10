"""器件降额核对：用立创器件参数与规格里的电源树，逐个器件核对应力与额定值，不需要 ngspice。

输入是规格和 `resolve_parts` 的结果（`easyboard parts --json` 同格式，含立创参数 params）；不预置任何器件数据，
额定值全部读自立创参数，应力来自规格（网络电压 voltageV / 名字里的电压、netProps.currentMa）。降额比例取自
calc.DERATING，与 `easyboard calc derate` 共用一张表（比例是经验值，公司规范不同时以规范为准，见 references/hardware/components.md）。

按参数字段识别器件种类（不看位号前缀），已核对的立创字段：
  电容       Voltage Rating / Voltage Rated + Value（…F）；Type 或描述含「电解」按铝电解，否则按陶瓷
  二极管     Voltage - DC Reverse(Vr)                      应力 = 相连电源网络的最高电压
  TVS / ESD  Reverse Stand-Off Voltage (Vrwm)、Maximum Clamping Voltage 或 Clamping Voltage（Type 为 TVS 时核对同网络器件耐压是否高于钳位）
  MOSFET     Drain to Source Voltage                       应力 = 漏极负载另一端的电源电压（不含感性尖峰）
  保险丝     Hold Current、Voltage - Max（自恢复）          应力 = 两端网络 netProps.currentMa 的最大值与网络电压
  稳压器     Output Current + Output Voltage，且在电源树的稳压器里：Voltage - Supply（单值为最大输入，a~b 为范围）
  电感       Saturation Current (Isat)，且接在降压芯片上：由芯片开关频率、Vin、Vout、电流算纹波与峰值
  电阻       Power(Watts) + Value（…Ω）：最坏静态功耗（上下拉按拉到另一极，总线终端按驱动芯片供电电压），见 _resistor_power

应力查不到的（网络电压未知、没写 currentMa）计入「跳过」并说明原因，不猜。结果与 lint 同格式：
  error  应力超过额定值（一定要改）
  warn   超过推荐的降额比例但未超额定（改，或在交付说明里写明理由）
  info   汇总：通过项数与跳过项
"""
from __future__ import annotations

import re

from ..calc import CalcError, buck_ripple, derate
from .power import power_tree, voltage_of
from .sch_layout import is_ground, is_power
from .spec import DesignSpec

VIN_TOLERANCE = 1.05   # 稳压器输入按电源 +5 % 容差核对
VIN_LOW_TOLERANCE = 0.95


def _vals(s) -> list[float]:
    from ..sim import parse_values
    return parse_values(s)


def _first(p: dict, *keys: str) -> float | None:
    for k in keys:
        v = _vals(p.get(k))
        if v:
            return v[0]
    return None


def classify(ref: str, part: dict) -> str | None:
    """按立创参数字段判断器件种类；认不出返回 None（不核对）。"""
    p = part.get("params") or {}
    desc = f"{p.get('Type', '')}{part.get('description', '')}"
    if "Drain to Source Voltage" in p:
        return "mosfet"
    if "Reverse Stand-Off Voltage (Vrwm)" in p:
        return "tvs"
    if "Hold Current" in p:
        return "fuse"
    if "Saturation Current (Isat)" in p or (ref.upper().startswith("L") and str(p.get("Value", "")).rstrip().endswith("H")):
        return "inductor"
    if "Voltage - DC Reverse(Vr)" in p:
        return "diode"
    if "Output Current" in p and "Output Voltage" in p:
        return "regulator"
    if ref.upper().startswith("C") and (p.get("Voltage Rating") or p.get("Voltage Rated")) and str(p.get("Value", "")).rstrip().endswith("F"):
        return "cap-aluminum" if "电解" in desc else "cap-ceramic"
    if p.get("Power(Watts)") and "Ω" in str(p.get("Value", "")):
        return "resistor"
    return None


class _Result:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.passed = 0
        self.skipped: list[tuple[str, str]] = []

    def skip(self, ref: str, why: str) -> None:
        self.skipped.append((ref, why))

    def judge(self, code: str, ref: str, label: str, kind: str, rating: float, stress: float, unit: str, entry: str, extra: str = "") -> None:
        if rating is None or stress is None:
            self.skip(ref, f"{label}的额定值或应力读不出来")
            return
        r = derate(kind, rating, stress)
        head = f"{ref} {label}：应力 {stress:.4g} {unit} / 额定 {rating:.4g} {unit} = {r['ratio']:.0%}"
        if r["ratio"] > 1:
            self.items.append({"level": "error", "code": code, "ref": ref,
                               "message": f"{head}，超过额定值；换额定值更高的器件（至少 {r['need_rated']:.4g} {unit}）[{entry}]{extra}"})
        elif r["verdict"] != "ok":
            self.items.append({"level": "warn", "code": code, "ref": ref,
                               "message": f"{head}，超过推荐的 {r['recommended']:.0%}；额定值至少取 {r['need_rated']:.4g} {unit}，或写明理由 [{entry}]{extra}"})
        else:
            self.passed += 1


def _oscillator_limits(spec, pins, params, res):
    # FE1.1s Rev. B12.13 SSOP-28 pp.7,9, note 1. The oscillator includes load capacitors.
    for host in spec.parts:
        if host.lcsc != "C9359":
            continue
        port = pins[host.ref]
        if "2" not in port or "3" not in port or port["2"] == port["3"]:
            continue
        signals = {port["2"], port["3"]}
        loads = []
        for p in spec.parts:
            nets = set(pins[p.ref].values())
            asset = params(p.ref)
            if (signals & nets and any(is_ground(n) for n in nets)
                    and classify(p.ref, {"params":asset}) == "cap-ceramic"):
                loads.append(p.ref)
            if not signals <= nets or "Load Capacitance" not in asset:
                continue
            esr = _vals(asset.get("Equivalent Series Resistance(ESR)"))
            if len(esr) != 1:
                res.skip(p.ref, f"{host.ref} 的晶振回路须核对该频点的最大 ESR（要求 ≤50 Ω）")
            elif esr[0] > 50:
                res.items.append({"level":"warn", "code":"D12", "ref":p.ref,
                    "message":f"{host.ref} FE1.1s 要求晶振最大 ESR ≤50 Ω，{p.ref} 器件参数为 {esr[0]:g} Ω。"
                              "请核对该频率档的原厂上限并选用满足条件的料号，实板另测起振。"})
            else:
                res.passed += 1
        if loads:
            res.items.append({"level":"warn","code":"D13","ref":host.ref,
                "message":f"{host.ref} FE1.1s 已集成晶振负载电容。时钟脚另接了 {'、'.join(sorted(loads))}；"
                           "按晶振 CL、内部与寄生电容核对外接电容是否应装，并验证起振裕量。"})


def _hub_output_caps(spec, pins, parts, switches, res):
    """USB 2.0 §7.2.4.1: nominal bypass on the physical USB-A side of the switch."""
    from .lint import USB_HUB_SYMBOLS
    hubs = [p for p in spec.parts if p.lcsc in USB_HUB_SYMBOLS]
    if len(hubs) != 1:
        return
    switched = {c["out"] for s in switches.values() for c in s["channels"]}
    outputs = {}
    # Native symbols of both receptacles: 1=VBUS/VCC, 4=GND. A shared rail counts once.
    for p in spec.parts:
        if p.lcsc in {"C456018", "C3034180"}:
            ends = pins[p.ref]
            if ends.get("1") in switched and "4" in ends:
                outputs.setdefault((ends["1"], ends["4"]), []).append(p.ref)
    if not outputs:
        res.skip(hubs[0].ref, "按本板的下游插口、开关输出和地脚人工核对热插拔旁路")
        return
    totals = dict.fromkeys(outputs, 0.0)
    unknown = []
    for p in spec.parts:
        ends = list(pins[p.ref].values())
        if len(ends) != 2:
            continue
        for rail in outputs:
            if set(ends) != set(rail):
                continue
            # Only catalog values with a capacitance unit measure charge storage.
            value = (parts.get(p.lcsc, {}).get("params", {}).get("Value", ""))
            if re.fullmatch(r"\s*\d+(?:\.\d+)?\s*[pnµμum]?F\s*", str(value)):
                totals[rail] += _vals(value)[0] * 1e6
            elif p.ref.upper().startswith("C") and p.lcsc not in {"C456018", "C3034180"}:
                unknown.append(p.ref)
    readings = "，".join(f"{'/'.join(refs)} {rail[0]} 对 {rail[1]} {totals[rail]:g} µF"
                        for rail,refs in outputs.items())
    total = sum(totals.values())
    if total < 120:
        note = f"；另核对容量待定的 {'、'.join(unknown)}" if unknown else ""
        res.items.append({"level":"warn","code":"D14","ref":hubs[0].ref,
            "message":f"识别的开关后 USB-A 旁路标称合计 {total:g} µF（{readings}）{note}。"
                      "USB 2.0 §7.2.4.1 要求每个集线器下游侧至少 120 µF 低 ESR 旁路。"
                      "按全部实际插口核对热插拔，输入侧、上游口和另一隔离电源的电容分别核算。"})
    else:
        res.skip(hubs[0].ref, f"下游标称容量 {total:g} µF（{readings}），有效容量、ESR 和插拔压降待核")


def check(spec: DesignSpec, parts: dict) -> dict:
    """返回 {items, checked, skipped}。items 与 lint 同格式（level / code / message，另带 ref）。"""
    tree = power_tree(spec)
    rails, regs = tree["rails"], tree["regulators"]
    pins = spec.pins_by_ref()
    lcsc = {p.ref: p.lcsc for p in spec.parts}
    res = _Result()
    volt = lambda n: 0.0 if is_ground(n) else voltage_of(n, spec.net_props)
    part = lambda r: parts.get(lcsc.get(r)) or {}
    params = lambda r: part(r).get("params") or {}
    kinds = {r: classify(r, part(r)) for r in lcsc if part(r) and "error" not in part(r)}
    max_volt = lambda nets: max((abs(v) for v in (volt(n) for n in nets) if v), default=None)

    def reach(nets, depth: int = 3) -> set:
        """从这些网络出发，沿串联的两脚保险丝 F*、二极管 D*、磁珠 FB* 能到达的网络（含自身，不含地）。"""
        seen = {n for n in nets if not is_ground(n)}
        frontier = set(seen)
        for _ in range(depth):
            nxt = set()
            for r2, ps2 in pins.items():
                if len(ps2) == 2 and re.match(r"^(F|D|FB)\d", r2.upper()) and frontier & set(ps2.values()):
                    nxt |= {n for n in ps2.values() if not is_ground(n)} - seen
            seen |= nxt
            frontier = nxt
        return seen

    for ref in lcsc:
        if not part(ref) or "error" in part(ref):
            res.skip(ref, "器件参数没有取到（料号未核对或解析失败）")
            continue
        kind, p, nets = kinds.get(ref), params(ref), list(pins.get(ref, {}).values())
        if kind in ("cap-ceramic", "cap-aluminum"):
            rating, v = _first(p, "Voltage Rating", "Voltage Rated"), max_volt(n for n in nets if not is_ground(n))
            if v is None:
                res.skip(ref, "电容所接网络电压未知")
            else:
                res.judge("D01", ref, "耐压", kind, rating, v, "V", "CMP-07" if kind == "cap-ceramic" else "CMP-03")
        elif kind == "diode":
            v = max_volt(nets)
            if v is None:
                res.skip(ref, "二极管所接网络电压未知")
            else:
                res.judge("D02", ref, "反向电压", "diode-vr", _first(p, "Voltage - DC Reverse(Vr)"), v, "V", "CMP-01",
                          "（反向电压按相连电源网络的最高电压估算，不含尖峰）")
        elif kind == "tvs":
            v = max_volt(n for n in nets if not is_ground(n))
            if v is None:
                res.skip(ref, "TVS 所接网络电压未知")
            else:
                res.judge("D03", ref, "关断电压", "tvs-standoff", _first(p, "Reverse Stand-Off Voltage (Vrwm)"), v, "V", "CMP-08")
            clamp = _first(p, "Maximum Clamping Voltage", "Clamping Voltage")   # 立创同类器件字段名不统一
            if clamp and "TVS" in str(p.get("Type", "")):
                weak = []
                for net in {n for n in nets if not is_ground(n)}:
                    for r2, ps2 in pins.items():
                        if r2 == ref or net not in ps2.values():
                            continue
                        k2, p2 = kinds.get(r2), params(r2)
                        lim = (_first(p2, "Voltage Rating", "Voltage Rated") if k2 in ("cap-ceramic", "cap-aluminum")
                               else _first(p2, "Voltage - DC Reverse(Vr)") if k2 == "diode"
                               else (_vals(p2.get("Voltage - Supply")) or [None])[-1] if k2 == "regulator" else None)
                        if lim and lim < clamp:
                            weak.append(f"{r2}（{lim:g} V）")
                if weak:
                    res.items.append({"level": "warn", "code": "D04", "ref": ref,
                                      "message": f"{ref} 钳位电压 {clamp:g} V 高于同网络器件的额定电压：{'、'.join(sorted(weak)[:4])}；"
                                                 "浪涌时它们要承受接近钳位的电压，换更高耐压的器件或钳位更低的 TVS（稳压器一栏取手册的工作输入上限，"
                                                 "绝对最大值以手册为准）[CMP-08]"})
                else:
                    res.passed += 1
        elif kind == "mosfet":
            names = spec.pin_names.get(ref) or {}
            drain = next((k for k, n in names.items() if n.upper() in ("D", "DRAIN") or n.upper().startswith("D")), None)
            if drain is None or drain not in pins[ref]:
                res.skip(ref, "没有写 pinNames，不知道哪个脚是漏极")
                continue
            dnet = pins[ref][drain]
            loads = [v for r2, ps2 in pins.items() if r2 != ref and dnet in ps2.values() for v in ps2.values() if v != dnet]
            v = max_volt(loads)
            if v is None:
                res.skip(ref, "漏极负载另一端的电源电压未知")
            else:
                res.judge("D05", ref, "漏源电压", "mosfet-vds", _first(p, "Drain to Source Voltage"), v, "V", "CMP-01",
                          "（按漏极负载另一端的电源电压估算，不含感性负载关断尖峰；以示波器实测峰值为准，见 LAY-04）")
        elif kind == "fuse":
            chain = reach(nets)   # 保险丝后面经二极管接到的电源轨才写了电流 / 电压（如 VIN_RAW → 保险丝 → VIN_F → 二极管 → VIN）
            i = max((float((spec.net_props.get(n) or {}).get("currentMa") or 0) / 1000 for n in chain), default=0)
            v = max_volt(chain)
            hold, vmax = _first(p, "Hold Current"), _first(p, "Voltage - Max")
            if i > 0 and hold:
                res.judge("D06", ref, "保持电流", "fuse-hold", hold, i, "A", "CMP-04", "（保持电流随温度升高而下降，按手册降额曲线再核对）")
            else:
                res.skip(ref, "保险丝所在回路的电源网络没有写 netProps.currentMa")
            if v and vmax:
                res.judge("D06", ref, "最大电压", "fuse-vmax", vmax, v, "V", "CMP-04")
        elif kind == "regulator":
            g = regs.get(ref)
            if not g:
                res.skip(ref, "不在电源树的稳压器里")
                continue
            vin, iout = volt(g["in"]), float(rails.get(g["out"], {}).get("currentMa") or 0) / 1000
            sup = _vals(p.get("Voltage - Supply"))
            if vin and sup:
                if len(sup) == 2 and "~" in str(p.get("Voltage - Supply")) and vin * VIN_LOW_TOLERANCE < sup[0]:
                    res.items.append({"level": "error", "code": "D07", "ref": ref,
                                      "message": f"{ref} 输入 {g['in']} 最低约 {vin * VIN_LOW_TOLERANCE:.2f} V 低于器件最小输入 {sup[0]:g} V [CMP-09]"})
                else:
                    res.judge("D07", ref, "输入电压", "reg-vin", sup[-1], vin * VIN_TOLERANCE, "V", "CMP-09", "（含电源 +5 % 容差）")
            else:
                res.skip(ref, "稳压器输入电压或器件最大输入未知")
            imax = _first(p, "Output Current")
            if iout > 0 and imax:
                res.judge("D08", ref, "输出电流", "ldo-current", imax, iout, "A", "CMP-09", f"（按 {g['out']} 的设计电流 currentMa）")
            else:
                res.skip(ref, f"{g['out']} 没有写 netProps.currentMa")
        elif kind == "resistor":
            _resistor_power(ref, p, nets, spec, pins, params, rails, volt, res)
        elif kind == "inductor":
            reg = next((r2 for r2, g in regs.items() if g.get("inductor") == ref), None)
            if reg is None:
                res.skip(ref, "不是降压芯片的电感，未核对")
                continue
            if _first(p, "Saturation Current (Isat)") is None:
                res.skip(ref, "立创参数里没有饱和电流，需读数据手册核对 Isat 与温升电流 [CMP-05]")
                continue
            g, l = regs[reg], _first(p, "Value")
            fsw = _first(params(reg), "Frequency - Switching")
            vin, vout = volt(g["in"]), volt(g["out"])
            iout = float(rails.get(g["out"], {}).get("currentMa") or 0) / 1000
            if not (l and fsw and vin and vout and iout):
                res.skip(ref, f"缺少电感量 / {reg} 开关频率 / 电压 / {g['out']} 的 currentMa")
                continue
            try:
                b = buck_ripple(vin, vout, iout, fsw, l)
            except CalcError as e:
                res.skip(ref, str(e))
                continue
            note = f"（{reg} 在 {fsw / 1e3:g} kHz、{vin:g} V → {vout:g} V、{iout:g} A 下纹波 {b['ripple_pp_a']:.2f} A 峰峰，峰值 {b['i_peak_a']:.2f} A）"
            res.judge("D09", ref, "饱和电流", "inductor-isat", _first(p, "Saturation Current (Isat)"), b["i_peak_a"], "A", "CMP-05", note)
            if _first(p, "Rated Current"):
                res.judge("D10", ref, "温升电流", "inductor-irms", _first(p, "Rated Current"), b["il_rms_a"], "A", "CMP-05")
    _hub_output_caps(spec, pins, parts, tree["loadSwitches"], res)
    _oscillator_limits(spec, pins, params, res)
    checked = res.passed + sum(1 for i in res.items if i["code"] != "D00")
    return {"items": res.items, "checked": checked, "passed": res.passed, "skipped": res.skipped}


def _resistor_power(ref: str, p: dict, nets: list, spec: DesignSpec, pins: dict, params, rails: dict, volt, res: _Result) -> None:
    """D11 电阻最坏静态功耗。仿真只算直流工作点，信号线上的电阻（上下拉、总线终端）在那里看不到电平变化，这里按最坏电平核对：
      两端都是电源 / 地      P = ΔV² / R；两端同电压（串在电源路径上）按网络 currentMa：P = I²R
      一端电源 / 地、一端信号  信号被拉到另一极时最坏：上拉按电源电压，下拉按信号网络的最高电平
      两端都是信号          同一颗芯片驱动两端（如 RS-485 的 A / B 之间的终端电阻）时按「一端高一端低」= 驱动芯片的供电电压；
                            否则是串联电阻（两端同一信号），稳态功耗≈0，不核对
    信号网络的最高电平 = netProps.voltageV，没写时取网络上带电源脚的芯片 / 连接器的最高供电电压；两脚跳线 JP* 按插上算（两端同一网络）。
    与 LED 串联的电阻由仿真按正向压降核对，这里不重复。"""
    if len(set(nets)) != 2:
        return
    ohm, pmax = _first(p, "Value"), _first(p, "Power(Watts)")
    if not ohm:
        res.skip(ref, "0 Ω 跳线的功耗取决于电流，未核对")
        return
    two_pin = {r for r, ps in pins.items() if len(ps) == 2}
    on = lambda net: [r for r, ps in pins.items() if net in ps.values()]
    fixed = lambda n: is_ground(n) or ((n in rails or is_power(n)) and volt(n) is not None)
    # 与 LED 串联：只看电阻的信号端（LED 另一端常接地 / 电源，不能因此把所有接地的电阻都算进来）
    if any(r2 != ref and r2 in two_pin and params(r2).get("Voltage - Forward(Vf)") for n in nets if not fixed(n) for r2 in on(n)):
        return
    group: dict[str, set] = {}
    for r2, ps in pins.items():
        if re.match(r"^JP\d", r2, re.I) and len(set(ps.values())) == 2:
            a, b = ps.values()
            merged = group.get(a, {a}) | group.get(b, {b})
            for n in merged:
                group[n] = merged
    grp = lambda n: group.get(n, {n})
    supply ={r2: max(volt(n) for n in ps.values() if fixed(n)) for r2, ps in pins.items()
              if r2 not in two_pin and any(fixed(n) and not is_ground(n) for n in ps.values())}

    def high(net):
        v = (spec.net_props.get(net) or {}).get("voltageV")
        if v:
            return float(v)
        vals = [supply[r2] for n in grp(net) for r2 in on(n) if r2 in supply]
        return max(vals) if vals else None

    a, b = nets
    external = sorted({r2 for n in nets for m in grp(n) for r2 in on(m)
                       if r2.upper().startswith(("J", "H", "P", "CN", "CON", "USB")) and not re.match(r"^JP\d", r2, re.I)})
    note = ""
    if fixed(a) and fixed(b):
        dv = abs(volt(a) - volt(b))
        if dv < 0.05 * max(abs(volt(a)), abs(volt(b))):
            i = max(float((spec.net_props.get(n) or {}).get("currentMa") or 0) for n in nets) / 1000
            if not i:
                res.skip(ref, f"串在电源路径上（{a} → {b}），功耗按电流算：电源网络写 netProps.currentMa")
                return
            stress, note = i * i * ohm, f"（按设计电流 {i * 1000:g} mA，P = I²R）"
        else:
            stress = dv * dv / ohm
    elif fixed(a) or fixed(b):
        rail, sig = (a, b) if fixed(a) else (b, a)
        # 分压点（信号端还有别的电阻接到另一个电位，如反馈分压）：电压由分压决定，仿真按直流工作点核对，这里不按芯片供电估
        is_res = lambda r2: "Ω" in str(params(r2).get("Value", ""))
        if any(r2 != ref and r2 in two_pin and is_res(r2) and any(fixed(n) and n != rail for n in pins[r2].values()) for r2 in on(sig)):
            return
        hs = high(sig)
        if is_ground(rail):
            if hs is None:
                res.skip(ref, f"{sig} 的最高电平未知（网络上没有带电源脚的芯片 / 连接器，也没写 netProps.voltageV）")
                return
            v = hs
        else:
            v = max(abs(volt(rail)), abs((hs or 0) - volt(rail)))
        stress, note = v * v / ohm, f"（{sig} 被拉到{'最高电平' if is_ground(rail) else '地'}时的最坏情况）"
    else:
        drivers = sorted(r2 for r2 in supply if set(pins[r2].values()) & grp(a) and set(pins[r2].values()) & grp(b))
        if not drivers:
            return
        ha, hb = high(a), high(b)
        if ha is None or hb is None:
            res.skip(ref, f"{a} / {b} 的最高电平未知")
            return
        v = max(ha, hb)
        stress = v * v / ohm
        via = lambda n: n + (f"（经跳线接 {'、'.join(sorted(grp(n) - {n}))}）" if len(grp(n)) > 1 else "")
        note = f"（{via(a)}、{via(b)} 由 {drivers[0]} 驱动成相反电平时两端电压最高约 {v:g} V（差分输出上限按供电电压））"
    if external and not (fixed(a) and fixed(b)):
        note += f"；网络接外部接口 {'、'.join(external)}，外部设备（如总线上的 5 V 收发器）可能加更高的电压，按实际核对"
    res.judge("D11", ref, "功耗", "resistor-power", pmax * 1000 if pmax else None, stress * 1000, "mW", "CMP-10", note)


def lint_items(spec: DesignSpec, parts: dict) -> list[dict]:
    """给 lint 用：核对问题 + 一条汇总 info（D00）。"""
    r = check(spec, parts)
    why: dict[str, list[str]] = {}
    for ref, w in r["skipped"]:
        why.setdefault(w, []).append(ref)
    skip = "；".join(f"{'、'.join(rs)}：{w}" for w, rs in why.items())
    msg = f"降额核对：共 {r['checked']} 项，通过 {r['passed']} 项" + (f"，跳过 {len(r['skipped'])} 项（{skip}）" if r["skipped"] else "")
    return r["items"] + [{"level": "info", "code": "D00", "message": msg}]


def summarize(r: dict) -> str:
    bad = [i for i in r["items"] if i["level"] in ("error", "warn")]
    head = f"通过 {r['passed']} / {r['checked']} 项" + (f"，跳过 {len(r['skipped'])} 项" if r["skipped"] else "")
    return head + "".join(f"；{i['code']} {i['message']}" for i in bad)
