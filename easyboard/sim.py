"""原理图仿真（ngspice）：由设计规格与立创器件参数生成电源网络的 SPICE 模型，跑直流工作点并核对。

不预置器件模型，全部从立创参数换算（取不到的参数在报告里写明假设）：
  电阻：Value（如 5.1kΩ）、Power(Watts)            → R；核对功耗 ≤ 额定的 50 %
  电容：Value                                        → C（直流开路）；耐压不在这里核对，见 design/derating.py（D01，不依赖 ngspice）
  发光二极管：Voltage - Forward(Vf) 范围、Forward Current → 二极管模型，取 Vf 中值在额定电流处拟合 IS（N = 2）；
             引脚 1 为阳极、2 为阴极（与立创 LED 符号一致）；核对点亮电流在 1 mA ~ 额定电流之间
  线性稳压器：Output Voltage、Voltage Dropout、Output Current → Vout = min(Vin − 压差, 额定输出)，输入电流 = 输出电流；
             核对压差余量、输出电流 ≤ 额定、功耗与散热（见 design/power.py）
  芯片：Current - Supply（如 CH340C 7 mA）→ 电源脚上的电流负载；精确型号的多电源脚按厂家条件分轨；
        没有器件电流参数的有源芯片才按该路电源的 typicalMa / currentMa 分摊；ESD 钳位端按对应型号的正常漏电建模；
        这路电源上还有对外供电的接口（电池座、排针）时，网络电流里含经接口流出的部分，改为整路合计一个负载，不记到芯片头上；
        Voltage - Supply 范围 → 核对所接电源电压
  来源连接器：按电源网络电压的电压源，串 0.1 Ω（线缆与接触电阻）
  LED 支路的驱动引脚（经电阻接到 LED 的芯片 / 晶体管引脚）按「点亮」建模：接在阴极一侧的输出低（灌电流，如低边 MOS），
  接在阳极一侧的输出高；内阻取 RDS(on)（分立 MOS），没有时按 25 Ω；同一引脚带多颗 LED 时共用一个源
  ngspice 输出里有 Error、或跑通但 0 项可核对时判为失败（不能写成「全部通过」）
主地为 0 节点。只做直流工作点（电源侧核对）；信号与时序不在此范围。
ngspice 查找顺序：环境变量 EASYBOARD_NGSPICE → PATH（Windows 优先 ngspice_con 控制台版）→ Windows 默认安装目录。
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .design.pcb_place import CONNECTOR_PREFIX
from .design.power import power_tree, voltage_of
from .design.sch_layout import is_ground, is_power
from .design.spec import DesignSpec

UNIT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
VT = 0.02585
DRIVE_R = 25.0
SOURCE_R = 0.1


def ngspice_hint() -> str:
    if sys.platform.startswith("linux"):
        return ("没有找到 ngspice：用发行版包管理器安装（Arch/CachyOS：sudo pacman -S ngspice；"
                "Debian/Ubuntu：sudo apt install ngspice；Fedora：sudo dnf install ngspice），"
                "或设置环境变量 EASYBOARD_NGSPICE 指向 ngspice 可执行文件")
    if sys.platform == "darwin":
        return "没有找到 ngspice：macOS 运行 brew install ngspice，或设置环境变量 EASYBOARD_NGSPICE"
    return "没有找到 ngspice：Windows 安装 ngspice 后设置环境变量 EASYBOARD_NGSPICE 指向 ngspice_con.exe"


def find_ngspice() -> str | None:
    env = os.environ.get("EASYBOARD_NGSPICE")
    if env and Path(env).expanduser().is_file():
        return str(Path(env).expanduser())
    for name in (("ngspice_con", "ngspice") if os.name == "nt" else ("ngspice", "ngspice_con")):
        p = shutil.which(name)
        if p:
            return p
    if os.name == "nt":
        for p in (r"C:\Spice64\bin\ngspice_con.exe", r"C:\Program Files\Spice64\bin\ngspice_con.exe",
                  r"C:\Program Files\ngspice\bin\ngspice_con.exe"):
            if Path(p).exists():
                return p
    return None


def parse_values(s: str | None) -> list[float]:
    """「5.1kΩ」→[5100]；「1.8V~2.4V」→[1.8, 2.4]；「1.1V@(800mA)」→[1.1, 0.8]；「62.5mW」→[0.0625]。"""
    out = []
    for num, pre in re.findall(r"(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)(?=[ΩFVAWHz%]|$|\s|[~@()；;,])", str(s or "")):
        out.append(float(num) * UNIT.get(pre, 1.0))
    return out


def _node(net: str, ground: str | None) -> str:
    if not net or (ground and net == ground) or is_ground(net):
        return "0"
    n = re.sub(r"[^0-9A-Za-z_]", "_", net).lower()
    return n


# Exact LCSC C5342108 part identity: Tokmas TJA1051T/3, not the similarly named NXP device.
# Tokmas datasheet: https://datasheet.lcsc.com/lcsc/2212301709_Tokmas-TJA1051T-3_C5342108.pdf
# VCC/VIO pin currents are separate in the exact part datasheet's Table 1 and Table 6; Table 6
# gives the operating conditions used below (normal, dominant, TXD=0 V; VIO dominant, TXD=0 V).
# FE1.1s Rev. B12.13 SSOP-28, recommended operating ranges p.15 (VDD5 / VD33).
SUPPLY_DOMAINS = {"C5342108": {"3": ("VCC", "4.5V~5.5V"), "5": ("VIO", "2.8V~5.5V")},
                  "C9359": {"20": ("VDD5", "4.5V~5.5V"), "21": ("VD33F", "3.0V~3.6V")}}

SUPPLY_CURRENT_DOMAINS = {
    ("C5342108", "Tokmas(托克马斯)", "TJA1051T/3"): {
        "3": {"domain": "VCC", "field": "Current - Supply", "expectedA": .070,
              "condition": "normal mode, CAN bus dominant, VTXD=0 V; maximum 70 mA",
              "source": "https://datasheet.lcsc.com/lcsc/2212301709_Tokmas-TJA1051T-3_C5342108.pdf"},
        "5": {"domain": "VIO", "currentA": .0005,
              "condition": "normal/silent mode, CAN bus dominant, VTXD=0 V; maximum 500 µA",
              "source": "https://datasheet.lcsc.com/lcsc/2212301709_Tokmas-TJA1051T-3_C5342108.pdf"},
    }
}

# Catalog C2830148 specifies 1 µA. MSKSEMI specifies at most 100 nA at 5 V.
# Keep the exact device and bias linked to the normal-operation load in the report.
ESD_VBUS_LEAKAGE = {
    ("C7519", "ST(意法半导体)", "USBLC6-2SC6"): {
        "pin": "5", "maxV": 5.25, "currentA": 150e-9,
        "condition": "ST DS4260 Rev 7 表 2：25 °C、反向电压 5.25 V，漏电上限 150 nA",
        "source": "https://www.st.com/resource/en/datasheet/usblc6-2.pdf"},
    ("C2687116", "UMW(友台半导体)", "USBLC6-2SC6"): {
        "pin": "5", "maxV": 5.0, "currentA": 1e-7,
        "condition": "UMW 手册：反向电压 5 V，漏电上限 100 nA",
        "source": "https://www.umw-ic.com/static/pdf/749d36401e6f80ff7287923f7e8764f4.pdf"},
    ("C2830148", "MSKSEMI(美森科)", "MSUSBLC6-2SC6"): {
        "pin": "5", "maxV": 5.0, "currentA": 1e-6,
        "condition": "目录漏电 1 µA，手册 5 V 下上限 100 nA；按较大值复算正常工作电流",
        "source": "https://atta.szlcsc.com/upload/public/pdf/source/20250825/6B4D79A5CE9C42429256D744EB2B30A6.pdf"}
}


def _exact_pin_current_loads(spec, pins, parts, rails):
    profiles, clamps = {}, []
    for part in spec.parts:
        record = parts.get(part.lcsc, {})
        rule = ESD_VBUS_LEAKAGE.get((part.lcsc, record.get("manufacturer"), record.get("manufacturerPart")))
        if rule is None:
            continue
        net = pins.get(part.ref, {}).get(rule["pin"])
        if net in rails:
            pin = {"pin": rule["pin"], "domain": "VBUS ESD clamp", "currentA": rule["currentA"],
                   "condition": rule["condition"],
                   "source": rule["source"]}
            profiles[part.ref] = {net: {"currentA": rule["currentA"], "pins": [pin]}}
            clamps.append({"ref": part.ref, "pin": rule["pin"], "net": net, "maxV": rule["maxV"]})
    return profiles, clamps


def _multi_rail_supply_currents(spec, pins, parts, rails):
    """Return verified per-rail currents only for an exact supplier/manufacturer model."""
    profiles, multi_rail_refs, messages = {}, set(), []
    for part in spec.parts:
        domains = SUPPLY_DOMAINS.get(part.lcsc)
        if not domains:
            continue
        connected = {pin: pins.get(part.ref, {}).get(pin) for pin in domains}
        connected = {pin: net for pin, net in connected.items() if net in rails}
        if len(connected) < 2:
            continue
        multi_rail_refs.add(part.ref)
        if len(set(connected.values())) < 2:
            continue
        record = parts.get(part.lcsc) or {}
        params = record.get("params") or {}
        manufacturer = str(record.get("manufacturer") or params.get("Manufacturer") or "").strip()
        mpn = str(record.get("manufacturerPart") or params.get("Manufacturer Part") or "").strip()
        model = SUPPLY_CURRENT_DOMAINS.get((part.lcsc, manufacturer, mpn))
        if not model:
            messages.append(f"{part.ref} ({manufacturer or 'manufacturer unknown'} {mpn or 'part unknown'}) has multiple supply rails; no exact-model per-pin current data was verified, so the aggregate Current - Supply field is not copied across rails")
            continue
        if set(model) != set(connected):
            messages.append(f"{part.ref} exact-model current map expects supply pins {sorted(model)}, PCB/rail data has {sorted(connected)}; per-rail current is not mapped")
            continue
        per_net = {}
        invalid = None
        for pin, rule in model.items():
            current = rule.get("currentA")
            if "field" in rule:
                values = parse_values(params.get(rule["field"]))
                if len(values) != 1 or not math.isclose(values[0], rule["expectedA"], rel_tol=0, abs_tol=1e-12):
                    invalid = f"{part.ref}.{pin} {rule['domain']} expected {rule['field']}={rule['expectedA'] * 1000:g} mA from the exact catalog item; received {params.get(rule['field'])!r}"
                    break
                current = values[0]
            net = connected[pin]
            entry = per_net.setdefault(net, {"currentA": 0.0, "pins": []})
            entry["currentA"] += current
            entry["pins"].append({"pin": pin, "domain": rule["domain"], "currentA": current,
                                  "condition": rule["condition"], "source": rule["source"]})
        if invalid:
            messages.append(invalid)
            continue
        profiles[part.ref] = per_net
    return profiles, multi_rail_refs, messages


def build_model(spec: DesignSpec, parts: dict, *, symbols: dict | None = None) -> dict:
    """parts：立创 C 编号 → resolve_parts 结果（含 params）。返回 {netlist, prints, meta, assumptions}。"""
    pins = spec.pins_by_ref()
    lcsc = {p.ref: p.lcsc for p in spec.parts}
    par = lambda r: (parts.get(lcsc[r]) or {}).get("params") or {}
    ground = next((n for n in spec.nets if is_ground(n)), None)
    tree = power_tree(spec)
    rails = tree["rails"]
    regs = tree["regulators"]
    conn = lambda r: r.upper().startswith(CONNECTOR_PREFIX)
    lines, meta, assumptions = [f"* EasyBoard 电源网络模型：{spec.name} / {spec.board_name or ''}"], {}, []
    node = lambda net: _node(net, ground)
    from .dc_supply import supply_paths
    native_names = None if symbols is None else {
        p.ref: {str(q["pinNumber"]): q["pinName"] for q in symbols[p.lcsc]["pins"]} for p in spec.parts}
    current_profiles, multi_rail_current_refs, current_profile_messages = _multi_rail_supply_currents(spec, pins, parts, rails)
    pin_current_profiles, clamp_limits = _exact_pin_current_loads(spec, pins, parts, rails)
    current_profiles.update(pin_current_profiles)
    meta["clampLimits"] = clamp_limits
    meta["currentLoads"] = []
    meta["loadCoverage"] = {}
    if current_profile_messages:
        meta["unmappedSupplyCurrents"] = current_profile_messages
        assumptions.extend(f"完整料号的引脚电流映射需核对：{message}" for message in current_profile_messages)
    for ref, per_net in current_profiles.items():
        for net, entry in per_net.items():
            meta["currentLoads"].append({"ref": ref, "net": net, "currentA": entry["currentA"],
                                          "pins": entry["pins"]})
            for pin_data in entry["pins"]:
                assumptions.append(f"{ref}.{pin_data['pin']} {pin_data['domain']} on {net}: {pin_data['currentA'] * 1000:g} mA; {pin_data['condition']}; source {pin_data['source']}")
    elements, notes, series_parts, links, driven, series_devices, unresolved = supply_paths(
        spec, pins, parts, rails, node, parse_values, symbol_names=native_names)
    if unresolved:
        meta["unmodeledSupplyPaths"] = unresolved
    lines.extend(elements)
    assumptions.extend(notes)
    # 已建模的整流及保护级输出由前级供电。监测排针只有明确作为同轨输入时才施加外部电压。
    supplied_by = {}
    for n,r in rails.items():
        for ref in r["source"]:
            if conn(ref) and n in pins[ref].values() and (n not in driven or spec.net_props.get(n,{}).get("source")==ref):
                supplied_by.setdefault(ref,set()).add(n)
    for known in supplied_by.values():
        pending=list(known)
        while pending:
            for n in links[pending.pop()]:
                if n not in known:
                    known.add(n)
                    pending.append(n)
    meta["seriesDevices"] = series_devices
    # 来源连接器
    for n, r in sorted(rails.items()):
        for s in r["source"]:
            if conn(s) and r["voltage"]:
                if n in driven and spec.net_props.get(n,{}).get("source")!=s: continue
                if n not in pins[s].values():
                    if n in supplied_by.get(s,set()): continue
                    message=f"{s} 没有焊盘直接接入 {n}；需按原理图补齐上游串联器件的直流模型"
                    meta.setdefault("unmodeledSupplyPaths", []).append(message)
                    assumptions.append(message)
                    continue
                lines += [f"Vsrc_{s}_{node(n)} src_{node(n)} 0 DC {r['voltage']:g}", f"Rsrc_{s}_{node(n)} src_{node(n)} {node(n)} {SOURCE_R:g}"]
                meta.setdefault("sources", []).append({"ref": s, "net": n, "vsrc": f"vsrc_{s}_{node(n)}".lower(), "v": r["voltage"]})
    # 两路负载开关各有导通电阻、电流和负载，输入电流通过真实直流支路相加。
    for ref, device in tree["loadSwitches"].items():
        for channel in device["channels"]:
            ch = channel["channel"]
            if channel["enable"] is None or is_ground(channel["enable"]):
                msg = f"{ref} 通道 {ch} 高有效 EN 未接或接地，不能为 {channel['out']} 供电"
                meta.setdefault("disabledOutputs", []).append(msg)
                assumptions.append(msg)
                continue
            tag = f"switch_{ref}_{ch}".lower()
            lines += [f"R{tag} {node(channel['in'])} {tag} {channel['ronOhm']:g}",
                      f"V{tag} {tag} {node(channel['out'])} 0"]
            meta.setdefault("switches", []).append({**channel,"ref":ref,"vsense":"v"+tag})
            assumptions.append(f"{ref} 通道 {ch} 按 EN 有效、稳态导通 {channel['ronOhm']:g} Ω；EN 网络 {channel['enable']}，未模拟控制时序、限流及反向电流")
    from .dc_supply import BUCK_BOOST_DC, buck_boost_dc
    for part in spec.parts:
        if part.lcsc in BUCK_BOOST_DC and part.ref not in regs:
            model = BUCK_BOOST_DC[part.lcsc]["model"]
            meta.setdefault("unmodeledSupplyPaths", []).append(f"{part.ref} {model} 的 VIN 和 VOUT 须接到不同的已声明电源轨")
    # 稳压器
    for ref, g in sorted(regs.items()):
        p = par(ref)
        if g.get("kind") == "buckBoost":
            dc, issue = buck_boost_dc(ref, lcsc[ref], pins, rails, par, parse_values, is_ground)
            if issue:
                meta.setdefault("unmodeledSupplyPaths", []).append(issue)
                continue
            i_, o_ = node(g["in"]), node(g["out"])
            tag = f"bb_{ref}".lower()
            setpoint = dc["vout"]
            eta = dc["efficiency"]
            lines.extend([f"B{tag} {tag}_out 0 V={setpoint:.9g}", f"V{tag} {tag}_out {o_} 0",
                          f"B{tag}_in {i_} 0 I=V({o_})*I(V{tag})/(max(V({i_}),0.5)*{eta:g})"])
            meta.setdefault("regulators", []).append({**g,**dc,"ref":ref,"vsense":"v"+tag})
            assumptions.append(f"{ref} {dc['model']} 以 VFB={dc['vref']:g} V 及 {dc['top']}/{dc['bottom']} 实际分压求得 {setpoint:.4f} V，按 {eta:.0%} 效率估算稳态输入功率。启动、限流动态、纹波、开关损耗和峰值电感电流需单独核对。")
            continue
        vout = (parse_values(p.get("Output Voltage")) or [voltage_of(g["out"], spec.net_props)])[0]
        imax = (parse_values(p.get("Output Current")) or [None])[0]
        i_, o_ = node(g["in"]), node(g["out"])
        if g.get("kind") == "buck":  # 降压：输出为额定电压，输入电流按功率守恒（效率按 85 %）
            vout = voltage_of(g["out"], spec.net_props) or vout
            efficiency = .85
            lines += [f"B{ref} {ref.lower()}_o 0 V = {vout:g}", f"Vs{ref} {ref.lower()}_o {o_} 0",
                      f"B{ref}in {i_} 0 I = V({o_}) * I(Vs{ref}) / (max(V({i_}), 0.5) * {efficiency:g})"]
            assumptions.append(f"{ref} 按降压建模：输出 {vout:g} V，效率 85 %")
            dropout = 0.0
        else:
            dropout = (parse_values(p.get("Voltage Dropout")) or [1.0])[0]
            if not p.get("Voltage Dropout"):
                assumptions.append(f"{ref} 没有压差参数，按 1.0 V")
            lines += [f"B{ref} {ref.lower()}_o 0 V = min(V({i_}) - {dropout:g}, {vout:g})",
                      f"Vs{ref} {ref.lower()}_o {o_} 0", f"F{ref} {i_} 0 Vs{ref} 1"]
        meta.setdefault("regulators", []).append({"ref": ref, "in": g["in"], "out": g["out"], "vout": vout, "dropout": dropout,
                                                 "dropoutSource": "器件参数" if p.get("Voltage Dropout") else "模型假设",
                                                 "imax": imax, "vsense": f"vs{ref}".lower(), "kind": g.get("kind", "ldo"),
                                                 **({"efficiency":efficiency} if g.get("kind") == "buck" else {})})
    # 二端无源器件与 LED
    leds = []
    # 零欧跳线约束两端等势。并联/成环的理想短接支路无法确定各自电流，只保留独立方程。
    joined = {}
    def root(net):
        while net in joined:
            net = joined[net]
        return net
    for ref, ps in sorted(pins.items()):
        if len(ps) != 2 or conn(ref) or ref in series_parts:
            continue
        p = par(ref)
        a, b = ps.get("1"), ps.get("2")
        if a is None or b is None:
            continue
        val = parse_values(p.get("Value"))
        if ref.upper().startswith("R") and val == [0.0]:
            a_node,b_node=node(a),node(b)
            ra,rb=root(a_node),root(b_node)
            if ra!=rb:
                joined[ra]=rb
                lines.append(f"Vlink_{ref} {a_node} {b_node} DC 0")
            assumptions.append(f"{ref} 按理想零欧短接约束两端等势；实际允许电流、接触压降按器件手册核对")
        elif ref.upper().startswith("R") and val:
            lines.append(f"R{ref} {node(a)} {node(b)} {val[0]:g}")
            meta.setdefault("resistors", []).append({"ref": ref, "r": val[0], "pmax": (parse_values(p.get("Power(Watts)")) or [None])[0]})
        elif ref.upper().startswith("C") and val:
            lines.append(f"C{ref} {node(a)} {node(b)} {val[0]:g}")
            meta.setdefault("caps", []).append({"ref": ref, "c": val[0], "vmax": (parse_values(p.get("Voltage Rating")) or [None])[0],
                                                "nets": [a, b]})
        elif p.get("Voltage - Forward(Vf)"):
            vf = parse_values(p.get("Voltage - Forward(Vf)"))
            vf_mid = sum(vf) / len(vf) if vf else 2.0
            i_rated = (parse_values(p.get("Forward Current")) or [0.02])[0]
            is_ = i_rated / math.exp(vf_mid / (2 * VT))
            lines += [f"D{ref} {node(a)} {node(b)} D{ref.lower()}", f".model D{ref.lower()} D(IS={is_:.3e} N=2)"]
            leds.append(ref)
            meta.setdefault("leds", []).append({"ref": ref, "vf": vf, "irated": i_rated, "pmax": (parse_values(p.get("Power(Watts)")) or [None])[0]})
    # LED 支路的驱动引脚：从 LED 两端沿两端点网络经电阻走到芯片 / 晶体管引脚。
    # 从阴极一侧走到的引脚灌电流（输出低，如低边 MOS 的漏极），从阳极一侧走到的拉电流（输出高）。
    # 同一引脚带多颗 LED 时只建一个源（ngspice 不允许重名器件）。
    two_pin = {r for r, ps in pins.items() if len(ps) == 2}
    drivers: dict = {}
    for led in leds:
        for start_pin in ("1", "2"):
            net, prev, seen = pins[led][start_pin], led, {led}
            for _ in range(4):
                if net in rails or is_ground(net):
                    break
                hits = [(r, k) for r, ps in pins.items() for k, v in ps.items() if v == net and r not in seen]
                ic = [(r, k) for r, k in hits if r not in two_pin and not conn(r)]
                if ic:
                    d = drivers.setdefault(ic[0], {"net": net, "sink": start_pin == "2", "leds": []})
                    d["leds"].append(led)
                    break
                nxt = [(r, k) for r, k in hits if r in two_pin]
                if not nxt:
                    break
                r, k = nxt[0]
                seen.add(r)
                net = next(v for kk, v in pins[r].items() if kk != k)
    for (r, k), d in drivers.items():
        supply = next((v for v in pins[r].values() if v in rails), None)
        level = 0.0 if d["sink"] else (voltage_of(supply, spec.net_props) or 3.3)
        rds = (parse_values(par(r).get("RDS(on)")) or [None])[0]   # 分立 MOS 用导通电阻，芯片引脚按 25 Ω
        rdrv = rds or DRIVE_R
        lines += [f"Vdrv_{r}_{k} drv_{r.lower()}_{k} 0 DC {level:g}", f"Rdrv_{r}_{k} drv_{r.lower()}_{k} {node(d['net'])} {rdrv:g}"]
        assumptions.append(f"{r}.{k} 驱动 {'、'.join(d['leds'])}：按点亮建模（输出{'低' if d['sink'] else '高'}，"
                           f"内阻 {rdrv:g} Ω{'，取 RDS(on)' if rds else ''}）")
    # 芯片负载。单电源芯片使用 LCSC Current - Supply；经完整型号和厂家核实的引脚电流按各自网络分配。
    def chip_current(ref, net):
        if ref in current_profiles:
            entry = current_profiles.get(ref, {}).get(net)
            return None if entry is None else entry["currentA"]
        if ref in multi_rail_current_refs:
            return None
        values = parse_values(par(ref).get("Current - Supply"))
        return values[0] if values else None

    # A one-contact header has no internal DC return. External loads belong to the rail.
    single_contacts = {ref for ref, nets in pins.items() if len(nets) == 1
                       and par(ref).get("Pin Structure") == "1x1P" and par(ref).get("Number of Pins") == "1P"}
    for n, r in sorted(rails.items()):
        ics = [x for x in r["loads"] if x not in two_pin and x not in single_contacts
               and not conn(x) and x not in regs and x not in series_parts]
        currents = {x: chip_current(x, n) for x in ics}
        unknown = [x for x in ics if currents[x] is None]
        budget = r["typicalMa"] or r["currentMa"]
        kind = "持续" if r["typicalMa"] else "设计"
        share = budget / 1000 / len(unknown) if budget and unknown else 0
        outs = [x for x in r["loads"] if conn(x)]   # 这路电源上对外供电的接口（电池座、排针）
        external = spec.net_props.get(n, {}).get("externalLoadMa")
        coverage = {"budgetMa": r["currentMa"], "typicalMa": r["typicalMa"],
                    "externalMa": external, "specified": sorted(set(ics) - set(unknown))}
        meta["loadCoverage"][n] = coverage
        if external is not None:
            lines.append(f"Iexternal_{node(n)} {node(n)} 0 DC {external / 1000:g}")
            assumptions.append(f"{n} 外部负载 {external:g} mA（externalLoadMa），板载负载单独建模")
            if unknown:
                known_ma = sum(currents[x] * 1000 for x in ics if x not in unknown)
                remaining = budget - known_ma - external
                if remaining > 0:
                    share = remaining / 1000 / len(unknown)
                else:
                    share = None
                    coverage["omitted"] = unknown
                    meta.setdefault("omittedLoads", []).append({
                        "net": n, "refs": unknown, "knownMa": known_ma,
                        "externalMa": external, "budgetMa": budget, "budgetKind": kind})
                    assumptions.append(f"{n} 已知及外部负载用完{kind}电流预算，{'、'.join(unknown)} 的供电电流待核")
        elif unknown and outs and budget:
            # 网络电流里含经接口流出的那部分（如充电器输出网络上的电池充电电流），分不出芯片自己用多少：
            # 合计成这路电源上的一个负载，总量不变，但不记到某颗芯片头上（否则报告会写成「芯片耗电 282 mA」）
            lines.append(f"Irest_{node(n)} {node(n)} 0 DC {budget / 1000:g}")
            coverage["pooled"] = unknown
            coverage["sharedPorts"] = outs
            assumptions.append(f"{'、'.join(unknown)} 没有供电电流参数，{n} 上还有对外接口 {'、'.join(outs)}，两者的电流分不开："
                               f"合计按 {n} 的{kind}电流 {budget:g} mA 作为这路电源的负载（工况待核，不是芯片自身的耗电）")
            share = None
        elif outs:
            coverage["unspecifiedPorts"] = outs
            assumptions.append(f"{n} 有对外接口 {'、'.join(outs)}，本工况未指定 externalLoadMa，未仿真外接负载")
        if unknown and share is not None:
            coverage["estimated"] = unknown
            coverage["shareMa"] = share * 1000
            coverage["budgetKind"] = kind
        for x in ics:
            known = currents[x]
            i_ = known if known is not None else (share or 0)
            if known is None and share is not None:
                if x in multi_rail_current_refs:
                    assumptions.append(f"{x} {n} current has no verified exact-model pin value, estimated as {n} {kind} budget share {i_ * 1000:g} mA")
                else:
                    assumptions.append(f"{x} 没有供电电流参数，按 {n} 的{kind}电流分摊 {i_ * 1000:g} mA（预算估算，工况待核）")
            if known is not None or share is not None:
                lines.append(f"I{x}_{node(n)} {node(n)} 0 DC {i_:g}")
                if x not in current_profiles:
                    meta["currentLoads"].append({"ref": x, "net": n, "currentA": i_,
                                                  "basis": "LCSC Current - Supply" if known is not None else f"{n} {kind} budget share"})
            p = par(x)
            if lcsc[x] not in SUPPLY_DOMAINS:
                meta.setdefault("ics", []).append({"ref": x, "net": n, "i": i_, "vrange": p.get("Voltage - Supply")})
    # 内置稳压器的 IC 也有自己的工作电压窗口。按真实接线取样，独立于它是否被归作负载。
    for part in spec.parts:
        for no, (domain, limits) in SUPPLY_DOMAINS.get(part.lcsc, {}).items():
            if no in pins.get(part.ref, {}):
                meta.setdefault("ics", []).append({"ref": part.ref, "domain": domain, "pin": no,
                                                   "net": pins[part.ref][no], "vrange": limits})
        if part.lcsc == "C9359" and part.ref in regs:
            assumptions.append(f"{part.ref} 内部稳压器模型仅传递外接负载。FE1.1s 手册第 17 页的双高速设备空闲总线典型核心电流 62 mA 未计入；峰值及各运行状态需另算。")
    # 直流工作点里没有源 / 负载的网络会悬空（如 RS-485 的 A、B、TERM），ngspice 解不唯一，
    # 稳压器支路电流可能被解成安培级假值（rs485-3v3 实测 1849 mA，5V 源却只有 -15 mA）。
    # 给每个网络加 1 GΩ 对地锚定，只影响数值稳定性（5 V 上泄漏 5 nA）。
    for n in sorted({node(n) for n in spec.nets} - {"0"}):
        lines.append(f"RLEAK_{n} {n} 0 1e9")
    nodes = sorted({node(n) for n in spec.nets} - {"0"})
    prints = [f"v({x})" for x in nodes] + [f"i({s['vsrc']})" for s in meta.get("sources", [])] + \
             [f"i({g['vsense']})" for g in meta.get("regulators", [])] + [f"@r{r['ref'].lower()}[i]" for r in meta.get("resistors", [])] + \
             [f"@d{d['ref'].lower()}[id]" for d in meta.get("leds", [])]
    prints += [f"i({sw['vsense']})" for sw in meta.get("switches", [])]
    circuit = "\n".join(lines) + "\n"
    commands = [".control", "op"] + [f"print {p}" for p in prints] + [".endc", ".end"]
    return {"netlist": circuit + "\n".join(commands) + "\n", "circuit": circuit, "prints": prints,
            "meta": meta, "assumptions": assumptions, "nodes": {node(n): n for n in spec.nets}}


def run_ngspice(cir: Path, exe: str | None = None, timeout: int = 60) -> dict:
    exe = exe or find_ngspice()
    if not exe:
        return {"ok": False, "skipped": True, "error": ngspice_hint()}
    r = subprocess.run([exe, "-b", str(cir)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    vals = {}
    for line in (r.stdout or "").splitlines():
        m = re.match(r"^\s*([@\w()#\[\].]+)\s*=\s*([-+0-9.eE]+)\s*$", line)
        if m:
            vals[m.group(1).lower()] = float(m.group(2))
    log = (r.stdout or "") + (r.stderr or "")
    # 网表有错时 ngspice 批处理仍可能返回 0（如重名器件：「device already exists, bail out」），按输出里的 Error 判失败
    err = ngspice_error(log)
    if not err and not (r.returncode == 0 and vals):
        err = f"ngspice 退出码 {r.returncode}，输出里没有数值"
    return {"ok": not err, "values": vals, "log": log, "exe": exe, **({"error": f"ngspice 运行失败：{err}"} if err else {})}


def ngspice_error(log: str) -> str | None:
    """ngspice 输出里第一处错误，连同其后两行（出错的网表行与原因）压成一行。"""
    rows = [x.strip() for x in log.splitlines() if x.strip()]
    for i, x in enumerate(rows):
        if re.match(r"^(Error\b|.*\bbail out\b|.*no simulations run)", x, re.I):
            return " ".join(rows[i:i + 3]) if x.lower().startswith("error on line") else x
    return None


def check(model: dict, vals: dict, spec: DesignSpec) -> list[dict]:
    """核对：电源电压、稳压器余量 / 电流 / 功耗、LED 电流、电阻功耗、芯片供电范围（电容耐压等器件降额见 design/derating.py）。"""
    out = []
    add = lambda ok, item, msg: out.append({"ok": ok, "item": item, "message": msg})
    m, nodes = model["meta"], model["nodes"]
    for message in m.get("unmodeledSupplyPaths", []):
        add(False, "入口至电源轨的串联通路", message)
    if m.get("unmodeledSupplyPaths"):
        # 诊断用的原始数值仍在 sim.log。缺少供电模型时高阻锚点的电压不代表板上工作点。
        return out
    for missing in m.get("omittedLoads", []):
        refs = "、".join(missing["refs"])
        add(False, f"{missing['net']} 板载负载覆盖",
            f"{refs} 的电流支路缺失。已知 {missing['knownMa']:g} mA、外部 {missing['externalMa']:g} mA，"
            f"{missing['budgetKind']}预算 {missing['budgetMa']:g} mA。请按器件型号和工作状态核对供电电流后复算。")
    for message in m.get("disabledOutputs", []):
        add(False, "负载开关使能", message)
    v = lambda net: vals.get(f"v({_node(net, None)})")
    for clamp in m.get("clampLimits", []):
        voltage = v(clamp["net"])
        add(voltage is not None and 0 <= voltage <= clamp["maxV"],
            f"{clamp['ref']}.{clamp['pin']} 钳位端工作电压",
            f"{clamp['net']} {voltage} V，正常漏电模型适用于 0 至 {clamp['maxV']:g} V")
    for device in m.get("seriesDevices", []):
        got_s,got_g=v(device["source"]),v(device["gate"])
        if is_ground(device["gate"]): got_g=0.0
        if got_s is None or got_g is None:
            add(False, f"{device['ref']} 栅源电压", "缺少额定导通条件的节点电压")
        else:
            add(got_s-got_g>=4.5, f"{device['ref']} 栅源电压",
                f"VSG {got_s-got_g:.3f} V，采用 {device['resistanceOhm']*1000:g} mΩ 的条件为 VSG ≥ 4.5 V")
    tree = power_tree(spec)
    for n, r in tree["rails"].items():
        got = v(n)
        if got is None or not r["voltage"]:
            continue
        err = (got - r["voltage"]) / r["voltage"]
        add(abs(err) <= 0.05, f"电源 {n}", f"{got:.3f} V（标称 {r['voltage']:g} V，偏差 {err * 100:+.1f} %，允许 ±5 %）")
    for g in m.get("regulators", []):
        vin, vout = v(g["in"]), v(g["out"])
        i = vals.get(f"i({g['vsense']})", 0)
        if vin is None or vout is None:
            continue
        if g.get("kind") == "buckBoost":
            v_enable = v(g["enable"])
            start_min, start_max = g["startup"]
            en_high = g["enableHigh"]
            vout_min, vout_max = g["output"]
            eta = g["efficiency"]
            add(start_min <= vin <= start_max and v_enable is not None and v_enable >= en_high,
                f"{g['ref']} 启动供电与使能", f"VIN {vin:.3f} V（启动 {start_min:g}–{start_max:g} V），EN {v_enable} V（高电平至少 {en_high:g} V）")
            add(vout_min <= g["vout"] <= vout_max and abs(vout - g["vout"]) <= .01 * g["vout"],
                f"{g['ref']} 反馈分压", f"设定 {g['vout']:.4f} V，工作点 {vout:.4f} V")
            if vin > 0:
                input_current = vout*i/(vin*eta)
                budget = spec.net_props[g["in"]].get("currentMa")
                if budget is not None:
                    add(input_current*1000 <= budget, f"{g['ref']} 输入支路电流", f"{input_current*1000:.1f} mA，入口总预算 {budget:g} mA，其他支路另计")
                add(True, f"{g['ref']} 估计变换损耗", f"{vout*i*(1/eta-1):.3f} W（{eta:.0%} 效率情景，非结温或限流实测）")
            continue
        if g.get("kind") == "buck":
            add(vin >= vout and vout >= g["vout"]*.98, f"{g['ref']} 降压工作点",
                f"输入 {vin:.3f} V，输出 {vout:.3f} V；占空比限制与纹波另核")
            key = f"i({g['vsense']})"
            if key not in vals:
                add(False, f"{g['ref']} 输出电流", "求解结果缺少降压输出支路电流")
                continue
            if g["imax"]:
                add(0 <= i <= g["imax"], f"{g['ref']} 输出电流", f"{i*1000:.1f} mA（额定 {g['imax']*1000:g} mA）")
            eta = g["efficiency"]
            add(i >= 0, f"{g['ref']} 估计变换损耗",
                f"{vout*i*(1/eta-1):.3f} W（输出功率按 {eta:.0%} 效率折算；包含变换器损耗，不代表芯片结温）")
            continue
        head = vin - vout
        add(head >= g["dropout"] - 1e-6 and vout >= g["vout"] * 0.98, f"{g['ref']} 压差余量", f"Vin {vin:.2f} V − Vout {vout:.2f} V = {head:.2f} V（{g['dropoutSource']}压差 {g['dropout']:g} V）")
        if g["imax"]:
            add(i <= g["imax"], f"{g['ref']} 输出电流", f"{i * 1000:.1f} mA（额定 {g['imax'] * 1000:.0f} mA）")
        add(True, f"{g['ref']} 功耗", f"{head * i:.3f} W（是否需要散热铺铜见布线步骤的电源策略）")
    converter_inputs = {g["in"] for g in m.get("regulators", []) if g.get("kind") == "buckBoost"}
    for source in m.get("sources", []):
        net = source["net"]
        if net in converter_inputs and "currentMa" in spec.net_props[net]:
            key = f"i({source['vsrc']})"
            if key in vals:
                ma = -1000 * vals[key]
                budget = spec.net_props[net]["currentMa"]
                add(0 <= ma <= budget, f"{source['ref']} 入口供电预算", f"{ma:.1f} mA / {budget:g} mA（同入口全部支路）")
            else:
                add(False, f"{source['ref']} 入口供电预算", "原始工作点缺少入口总电流")
    for net, props in spec.net_props.items():
        if "externalLoadMa" not in props:
            continue
        meters = [(f"i({g['vsense']})", 1) for g in m.get("regulators", []) if g["out"] == net]
        meters += [(f"i({g['vsense']})", 1) for g in m.get("switches", []) if g["out"] == net]
        meters += [(f"i({s['vsrc']})", -1) for s in m.get("sources", []) if s["net"] == net]
        if meters and all(k in vals for k, _ in meters):
            current_ma = sum(sign * vals[k] for k, sign in meters) * 1000
            budget = tree["rails"][net]["currentMa"]
            add(current_ma <= budget + 0.01, f"{net} 满载电流预算",
                f"合计 {current_ma:.1f} mA / 设计 {budget:g} mA（含外部 {props['externalLoadMa']:g} mA）")
        else:
            add(False, f"{net} 满载电流预算", "无法从输出稳压器或电源入口读取总电流")
    for d in m.get("leds", []):
        i = vals.get(f"@d{d['ref'].lower()}[id]")
        if i is None:
            continue
        ok = 1e-3 <= i <= d["irated"]
        add(ok, f"{d['ref']} 电流", f"{i * 1000:.2f} mA（建议 1 mA ~ 额定 {d['irated'] * 1000:.0f} mA）")
    for r_ in m.get("resistors", []):
        i = vals.get(f"@r{r_['ref'].lower()}[i]")
        if i is None or not r_["pmax"]:
            continue
        pw = i * i * r_["r"]
        add(pw <= 0.5 * r_["pmax"], f"{r_['ref']} 功耗", f"{pw * 1000:.2f} mW（额定 {r_['pmax'] * 1000:g} mW，按 50 % 降额）")
    for ic in m.get("ics", []):
        rng = parse_values(ic.get("vrange"))
        got = v(ic["net"])
        if got is None or not rng:
            continue
        ok = (rng[0] * 0.97 <= got <= rng[-1] * 1.03) if len(rng) == 2 and "~" in str(ic["vrange"]) else any(abs(got - x) <= 0.1 * x for x in rng)
        if "domain" in ic:
            ok = rng[0] <= got <= rng[-1]
        pin = f".{ic['pin']} {ic['domain']}" if "domain" in ic else ""
        add(ok, f"{ic['ref']}{pin} 供电", f"{got:.2f} V（器件参数 {ic['vrange']}）")
    return out


def coverage_summary(rails: dict) -> str:
    """按位号去重。预算分摊、接口合计和缺项都不能证明同时满载。"""
    notes = []
    for key, label in (("estimated", "预算分摊"), ("pooled", "与接口合计"),
                       ("omitted", "未建模"), ("unspecifiedPorts", "外载未指定")):
        refs = {ref for rail in rails.values() for ref in rail.get(key, [])}
        if refs:
            notes.append(f"{label} {len(refs)} 件")
    return " · ".join(["直流工作点", *notes, "同时满载另核"])


def simulate(spec: DesignSpec, parts: dict, out_dir: Path, *, symbols: dict | None = None,
             lceda_extension: Path | None = None) -> dict:
    """生成模型、运行 ngspice、核对，并把 sim.cir / sim.log / sim.md 写入 out_dir。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    model = build_model(spec, parts, symbols=symbols)
    cir = out_dir / "sim.cir"
    if lceda_extension is None:
        cir.write_text(model["netlist"], encoding="utf-8")
        r = run_ngspice(cir)
    else:
        from .eda.ngspice import run_extension
        r = run_extension(model, cir, lceda_extension)
    (out_dir / "sim.log").write_text(r.get("log", r.get("error", "")), encoding="utf-8")
    checks = check(model, r["values"], spec) if r["ok"] else []
    if r["ok"] and not checks:  # 跑通但一项都核对不了（打印的量全缺）也不能算通过
        r = {**r, "ok": False, "error": "ngspice 输出里没有可核对的电压 / 电流（0 项），模型或打印语句有误"}
    md = ["# 电源网络仿真（ngspice 直流工作点）", "", f"引擎：{r.get('exe') or '未找到'}", ""]
    if not r["ok"]:
        md += [f"**仿真失败，没有核对任何一项**：{r['error']}", "", "模型见 sim.cir，ngspice 输出见 sim.log。"]
        (out_dir / "sim.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        return {"ok": False, "skipped": r.get("skipped", False), "exe": r.get("exe"), "error": r["error"], "checks": [], "assumptions": model["assumptions"],
                "currentLoads": model["meta"].get("currentLoads", []), "unmappedSupplyCurrents": model["meta"].get("unmappedSupplyCurrents", [])}
    coverage = model["meta"]["loadCoverage"]
    md.extend([coverage_summary(coverage), ""])
    for net, rail in coverage.items():
        for key, label in (("estimated", "按预算分摊"), ("pooled", "与接口合计"),
                           ("omitted", "未建模"), ("unspecifiedPorts", "外载未指定")):
            if key in rail:
                md.append(f"- {net} {label} {'、'.join(rail[key])}")
    md.append("")
    md += [("- ✓ " if c["ok"] else "- ✗ ") + f"{c['item']}：{c['message']}" for c in checks]
    md += ["", "## 建模假设", ""] + [f"- {a}" for a in model["assumptions"]] + ["", "模型见 sim.cir，ngspice 输出见 sim.log。"]
    (out_dir / "sim.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "assumptions": model["assumptions"], "exe": r["exe"],
            "loadCoverage": coverage,
            "currentLoads": model["meta"].get("currentLoads", []), "unmappedSupplyCurrents": model["meta"].get("unmappedSupplyCurrents", [])}


def brief(res: dict) -> list[str]:
    """紧凑结果：电源、稳压器、LED 逐项；电阻 / 电容 / 供电只给通过数与不通过项。"""
    if res.get("error"):  # 以 ✗ 开头：调用方按 ✗ 统计不通过项，失败不能被算成「全部通过（0 项）」
        return ["✗ " + res["error"]]
    out, groups = [], {}
    for c in res["checks"]:
        key = next((k for k in ("功耗", "耐压", "供电") if c["item"].endswith(k) and not c["item"].startswith("U")), None)
        if key and c["ok"]:
            groups.setdefault(key, 0)
            groups[key] += 1
            continue
        out.append(("✓ " if c["ok"] else "✗ ") + f"{c['item']}：{c['message']}")
    out += [f"✓ {k}核对 {n} 项通过" for k, n in groups.items()]
    if "loadCoverage" in res:
        out.append(coverage_summary(res["loadCoverage"]))
    return out
