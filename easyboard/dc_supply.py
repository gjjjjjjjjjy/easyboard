"""电源入口中已核实的串联通路，用于额定正向、室温静态压降分析。"""
from collections import defaultdict
import re

from .circuits import diode_pin_numbers


# SART S1206-S revision D, p.1, Max Cold DCR at 25 °C (test current ≤10% of fuse rating).
# TECH PUBLIC device data sheets, RDS(on) at VGS = -4.5 V, 25 °C; verify this bias after solving.
# C146252: https://jlcpcb.com/partdetail/LCSC-SMD1206P050TF15/C146252
# Initial 0.15 ohm is a minimum. Use post-trip resistance maximum for a conservative recovered DC case.
FUSE_OHM = {"C845156": ("SART S1206-S-2.0A", .103, "25 °C 最大冷态电阻"),
            "C553930": ("SART S1206-S-3.0A", .041, "25 °C 最大冷态电阻"),
            "C146252": ("Yenji SMD1206P050TF/15", .750, "复位后室温最大电阻 R1max")}
PMOS_ON_OHM = {"C2940629": ("TECH PUBLIC DMG2305UX", .052),
               "C5122042": ("TECH PUBLIC SI2333DS", .020)}


def supply_paths(spec, pins, parts, rails, node, values, *, symbol_names=None):
    elements, notes, components = [], [], set()
    names_by_ref = spec.pin_names if symbol_names is None else symbol_names
    unresolved = []
    series_devices=[]
    links, directed_outputs = defaultdict(set), set()
    for part in spec.parts:
        ref = part.ref
        nets = pins.get(ref, {})
        names = {label.upper(): nets[pin] for pin, label in names_by_ref.get(ref, {}).items() if pin in nets}
        params = parts.get(part.lcsc, {}).get("params", {})
        diode = diode_pin_numbers(names_by_ref.get(ref, {}))
        fuse = part.lcsc in FUSE_OHM or "Hold Current" in params or re.fullmatch(r"F[0-9]+", ref, re.I)
        if fuse and len(nets) == 2 and len(set(nets.values())) == 2 and set(nets.values()) <= set(rails):
            a, b = nets.values()
            if part.lcsc in FUSE_OHM:
                model, resistance, condition = FUSE_OHM[part.lcsc]
            else:
                field = "Resistance - Post Trip (R1) (Max)"
                raw = params.get(field, "")
                match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(m?)(?:Ω|ohms?)\s*", str(raw), flags=re.ASCII)
                if match is None or float(match[1]) == 0:
                    unresolved.append(f"{ref} ({part.lcsc}) 串接 {a} 与 {b}，缺少可核对的复位后最大电阻或最大冷态电阻。"
                                      "按完整料号、单位和测试工况补入模型，仅有保持电流或初始最小电阻不足以计算压降。")
                    continue
                factor = .001 if match[2] == "m" else 1.
                resistance = float(match[1])*factor
                model, condition = part.lcsc, field
            elements.append(f"Rfuse_{ref} {node(a)} {node(b)} {resistance:g}")
            notes.append(f"{ref} 按 {model} 的{condition} {resistance:g} Ω；温升与过流保护动作需另核")
            links[b].add(a)
        elif ("Current - Rectified" in params and len(set(nets.values())) == 2
              and set(nets.values()) <= set(rails) and diode is None):
            unresolved.append(f"{ref} ({part.lcsc}) 连接两路电源，缺少阳极 A / 阴极 K 的焊盘证据；"
                              "请读取原生符号或按手册标明极性。诊断排针不能代替供电入口。")
            directed_outputs.update(nets.values())
            continue
        elif diode is not None and set(diode) <= set(nets) and "Voltage - Forward(Vf@If)" in params:
            a, b = (nets[number] for number in diode)
            if a not in rails or b not in rails: continue
            vi = values(params["Voltage - Forward(Vf@If)"])
            if len(vi)!=2 or min(vi)<=0:
                unresolved.append(f"{ref} ({part.lcsc}) 的正向压降和测试电流不完整")
                directed_outputs.add(b)
                continue
            # 单点参数不能外推整条二极管曲线。以正向上限固定压降估算导通路径，阻断反向电流。
            # 线性受控电流源只在 Va - Vk > Vf 时导通。1 mΩ 为导通区数值斜率。
            elements.append(f"Brect_{ref} {node(a)} {node(b)} I=max(V({node(a)},{node(b)})-{vi[0]:g},0)/0.001")
            notes.append(f"{ref} 依据阳极和阴极建模，使用 {vi[1]:g} A 时的 {vi[0]:g} V 压降上界估算正向导通；反向漏电与热插拔需另核")
            directed_outputs.add(b)
        elif part.lcsc in PMOS_ON_OHM and set(names)>={"G","S","D"}:
            a,b,g=names["D"],names["S"],names["G"]
            if a not in rails or b not in rails: continue
            # 本工况只支持栅极由单个电阻直连地的高侧 P 沟道防反接结构。
            others=[(p,num) for p,ps in pins.items() if p!=ref for num,net in ps.items() if net==g]
            if len(others)!=1: continue
            pull,num=others[0]
            if not pull.startswith("R") or {node(n) for n in pins[pull].values()}!={node(g),"0"}: continue
            model, resistance = PMOS_ON_OHM[part.lcsc]
            series_devices.append({"ref":ref,"source":b,"gate":g,"resistanceOhm":resistance})
            elements.append(f"Rpmos_{ref} {node(a)} {node(b)} {resistance:g}")
            notes.append(f"{ref} 使用 {model} 的 {resistance*1000:g} mΩ 导通参数，只适用于正向供电且 VSG ≥ 4.5 V 的室温工作点；反向供电需单独建模")
            directed_outputs.add(b)
        else:
            continue
        components.add(ref)
        links[a].add(b)
    return elements, notes, components, links, directed_outputs, series_devices, unresolved


def tps630702_dc(ref, pins, params, values, is_ground):
    """TI SLVSC58B §§8.4, 9. VIN, VOUT, LX pins verified for RNM adjustable TPS630702."""
    ps = pins[ref]
    needed = {"1","3","4","5","7","9","10","11","12","14","15"}
    if not needed <= ps.keys() or not all(is_ground(ps[k]) for k in ("4","10","15")):
        return {}, f"{ref} 可调 TPS630702 稳态模型需要电源和反馈脚齐全、GND/PGND 接地、VSEL 为低"
    sw = {ps["9"], ps["11"]}
    inductors = [r for r,p in pins.items() if r.startswith("L") and len(p)==2 and set(p.values())==sw]
    if len(sw)!=2 or len(inductors)!=1:
        return {}, f"{ref} 的 L1 和 L2 开关脚之间应有一颗电感"
    def divider(end):
        return [r for r,p in pins.items() if r.startswith("R") and len(p)==2 and set(p.values())=={ps["5"], end}]
    upper, lower = divider(ps["7"]), divider(ps["4"])
    if len(upper)!=1 or len(lower)!=1:
        return {}, f"{ref} 的 VOUT、FB、GND 之间未找到唯一反馈分压"
    rt = values(params(upper[0]).get("Value"))
    rb = values(params(lower[0]).get("Value"))
    if len(rt)!=1 or len(rb)!=1 or min(rt[0],rb[0])<=0:
        return {}, f"{ref} 的反馈电阻阻值缺失或不适用于该分压模型"
    return {"vout":.8*(1+rt[0]/rb[0]),"top":upper[0],"bottom":lower[0],"enable":ps["14"]}, ""
