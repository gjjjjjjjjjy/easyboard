"""电源入口中已核实的串联通路，用于额定正向、室温静态压降分析。"""
from collections import defaultdict

from .circuits import diode_pin_numbers


# SART S1206-S revision D, p.1, Max Cold DCR at 25 °C (test current ≤10% of fuse rating).
# TECH PUBLIC device data sheets, RDS(on) at VGS = -4.5 V, 25 °C; verify this bias after solving.
FUSE_COLD_OHM = {"C845156": ("SART S1206-S-2.0A", .103),
                 "C553930": ("SART S1206-S-3.0A", .041)}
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
        if part.lcsc in FUSE_COLD_OHM and set(nets) == {"1", "2"}:
            a, b = nets["1"], nets["2"]
            if a not in rails or b not in rails: continue
            model, resistance = FUSE_COLD_OHM[part.lcsc]
            elements.append(f"Rfuse_{ref} {node(a)} {node(b)} {resistance:g}")
            notes.append(f"{ref} 按 {model} 的 25 °C 最大冷态电阻 {resistance:g} Ω；发热和熔断时间需另核")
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
