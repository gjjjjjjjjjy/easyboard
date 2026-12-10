"""电源入口中已核实的串联通路，用于额定正向、室温静态压降分析。"""
from collections import defaultdict


def supply_paths(spec, pins, parts, rails, node, values):
    elements, notes, components = [], [], set()
    series_devices=[]
    links, directed_outputs = defaultdict(set), set()
    for part in spec.parts:
        ref = part.ref
        nets = pins.get(ref, {})
        names = {label.upper(): nets[pin] for pin, label in spec.pin_names.get(ref, {}).items() if pin in nets}
        params = parts.get(part.lcsc, {}).get("params", {})
        if part.lcsc == "C845156" and set(nets) == {"1", "2"}:
            a, b = nets["1"], nets["2"]
            if a not in rails or b not in rails: continue
            elements.append(f"Rfuse_{ref} {node(a)} {node(b)} 0.103")
            notes.append(f"{ref} 按 SART S1206-S-2.0A 的 25 °C 最大冷态电阻 0.103 Ω；发热和熔断时间需另核")
            links[b].add(a)
        elif set(names) >= {"A", "K"} and "Voltage - Forward(Vf@If)" in params:
            a, b = names["A"], names["K"]
            if a not in rails or b not in rails: continue
            vi = values(params["Voltage - Forward(Vf@If)"])
            if len(vi)!=2 or min(vi)<=0: continue
            # 单点参数不能外推整条二极管曲线。以正向上限固定压降估算导通路径，阻断反向电流。
            # 线性受控电流源只在 Va - Vk > Vf 时导通。1 mΩ 为导通区数值斜率。
            elements.append(f"Brect_{ref} {node(a)} {node(b)} I=max(V({node(a)},{node(b)})-{vi[0]:g},0)/0.001")
            notes.append(f"{ref} 依据阳极和阴极建模，使用 {vi[1]:g} A 时的 {vi[0]:g} V 压降上界估算正向导通；反向漏电与热插拔需另核")
            directed_outputs.add(b)
        elif part.lcsc=="C2940629" and set(names)>={"G","S","D"}:
            a,b,g=names["D"],names["S"],names["G"]
            if a not in rails or b not in rails: continue
            # 本工况只支持栅极由单个电阻直连地的高侧 P 沟道防反接结构。
            others=[(p,num) for p,ps in pins.items() if p!=ref for num,net in ps.items() if net==g]
            if len(others)!=1: continue
            pull,num=others[0]
            if not pull.startswith("R") or {node(n) for n in pins[pull].values()}!={node(g),"0"}: continue
            series_devices.append({"ref":ref,"source":b,"gate":g})
            elements.append(f"Rpmos_{ref} {node(a)} {node(b)} 0.052")
            notes.append(f"{ref} 使用 TECH PUBLIC DMG2305UX 的 52 mΩ 导通参数，只适用于正向供电且 VSG ≥ 4.5 V 的室温工作点；反向供电需单独建模")
            directed_outputs.add(b)
        else:
            continue
        components.add(ref)
        links[a].add(b)
    return elements, notes, components, links, directed_outputs, series_devices
