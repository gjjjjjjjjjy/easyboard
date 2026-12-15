"""设计规格检查：在运行前指出缺漏与不规范之处，使不同模型写出的规格得到同样的反馈。

结果分三级：error（会导致错误结果，必须改）、warn（会用保守默认值，建议补）、info（程序会自动推断）。
所有设计决定（排布、线宽、铺铜、布线）都由程序按固定规则给出，模型只通过规格影响结果。
"""
from __future__ import annotations

import re

from .netclass import net_kind, reference_ground
from .sch_layout import is_ground, is_power
from .spec import DesignSpec

IC_MIN_PINS = 3


def lint(spec: DesignSpec, parts: dict | None = None) -> list[dict]:
    """parts：`resolve_parts` 结果（立创参数）。给了才做器件降额核对（D01–D11，见 design/derating.py），不给就只检查规格本身。"""
    out: list[dict] = []
    add = lambda level, code, msg: out.append({"level": level, "code": code, "message": msg})
    pins = spec.pins_by_ref()
    block_of = {r: n for n, rs in spec.blocks for r in rs}

    for net, ends in spec.nets.items():
        if len(ends) < 2:
            add("error", "L01", f"网络 {net} 只有 {len(ends)} 个端点，连不成线；检查是否漏写或引脚号写错")
    lonely = [p.ref for p in spec.parts if not pins.get(p.ref)]
    if lonely:
        add("error", "L14", f"{'、'.join(lonely)} 在 parts 里，但没有一个引脚写进 nets（会被贴到板上却不接线）；补上连接或删掉该器件")
    for net in sorted(spec.differential_nets):
        if is_power(net) or is_ground(net) or spec.net_props.get(net, {}).get("kind") in ("power", "ground"):
            add("error", "L18", f"差分对使用了电源或地网络 {net}")
    if spec.copper_layers > 2 and reference_ground(spec) is None:
        add("error", "L17", "四层及以上的板子需要明确的主参考地：使用唯一的地网络，或在多个地网络中将板级参考地命名为 GND")
    power = {n for n in spec.nets if net_kind(n, spec.net_props) == "power"}
    for n in sorted(power):
        if not spec.net_props.get(n, {}).get("currentMa"):
            add("warn", "L02", f"电源网络 {n} 未写 netProps.{n}.currentMa，线宽按电源下限 15 mil，不会分区铺铜；请按负载估算电流")
    if not any(is_ground(n) for n in spec.nets):
        add("error", "L03", "没有地网络（GND / AGND / VSS 等），无法铺地平面")
    for n in spec.nets:
        if not (is_power(n) or is_ground(n)) and n.upper() in ("VCC", "VDD", "POWER", "PWR") and n not in spec.net_props:
            add("warn", "L04", f"网络 {n} 像电源但未被识别，请在 netProps 里写 kind: power")

    ics = [r for r, ps in pins.items() if len(ps) >= IC_MIN_PINS]
    for r in ics:
        if r not in spec.pin_names and not r.upper().startswith(("J", "H", "P", "CN", "USB")):
            add("warn", "L05", f"芯片 {r} 未写 pinNames，无法按手册核对编辑器符号的引脚名")
    if spec.blocks:
        for r in pins:
            if r not in block_of:
                add("info", "L06", f"{r} 未归入任何功能块，将放入「其他」")
        for c, ps in pins.items():
            nets = set(ps.values())
            if len(ps) == 2 and any(is_ground(n) for n in nets) and any(n in power for n in nets):
                pnet = next(n for n in nets if n in power)
                owners = [r for r in ics if pnet in pins[r].values() and not r.upper().startswith(("J", "H", "P"))]
                same_block = [r for r, ps2 in pins.items() if r != c and block_of.get(r) == block_of.get(c) and pnet in ps2.values()]
                if owners and not same_block:
                    add("warn", "L07", f"滤波电容 {c}（{pnet}）不在它所服务芯片 {owners} 的功能块里；人工审核时应与芯片放在一起")
    else:
        add("info", "L08", "未写 blocks，功能块由程序按连接关系推断（芯片 + 外围 + 滤波电容）")
    for n, g in spec.net_props.items():
        if g.get("pour") and float(g.get("currentMa") or 0) < 1000:
            add("info", "L10", f"{n} 写了 pour: true，但电流 < 1 A；电源铺铜一般只用于散热或大电流（程序会按稳压器功耗自动判断），确认是否需要")
    from .power import power_tree
    tree = power_tree(spec)
    for c in tree["checks"]:
        add("warn", "L11", c["message"])
    for n, props in spec.net_props.items():
        if "externalLoadMa" not in props:
            continue
        load = props["externalLoadMa"]
        if n not in tree["rails"]:
            add("error", "L21", f"{n} 的 externalLoadMa 需要写在已接线的电源网络上")
        elif load > tree["rails"][n]["currentMa"]:
            add("error", "L21", f"{n} 对外负载 {load:g} mA 超过本路 currentMa；计入板载和外部负载再核算")
    for n, r in tree["rails"].items():
        conns = [x for x in r["loads"] if x.upper().startswith(("J", "H", "P", "CN", "USB"))]
        if conns and not (spec.net_props.get(n) or {}).get("source"):
            add("info", "L12", f"{n} 取 {r['source']} 为来源，{conns} 视为对外输出；不对时在 netProps.{n}.source 指定")
    from .critical import critical_paths, routing_advice
    for msg in routing_advice(spec, critical_paths(spec)):
        add("warn", "L24", msg)
    out += _check_described_pinouts(spec, pins)
    if parts:
        from .derating import lint_items
        out += lint_items(spec, parts)
    if not spec.board_auto and min(spec.board_mm) <= 0:
        add("error", "L09", "固定板框尺寸无效")
    return out


CONNECTOR = ("J", "H", "P", "CN", "CON", "USB")


def connector_pinout(pins_of: dict[str, str]) -> list[tuple[str, str]]:
    """连接器各脚按编号排序：[(脚号, 网络), …]。"""
    key = lambda k: (0, int(k), "") if k.isdigit() else (1, 0, k)
    return sorted(pins_of.items(), key=lambda kv: key(kv[0]))


def _check_described_pinouts(spec: DesignSpec, pins: dict) -> list[dict]:
    """L13：描述里写的接口线序必须与网络一致。描述是自由文字，模型常把排针顺序写错（例如写成 GND/5V/3V3，实际 1 脚是 5V）。
    在描述中找「A/B/C」「A、B、C」这类 ≥ 3 个网络名的序列；若它们都是某个连接器上的网络，而顺序与该连接器按脚号排列的顺序不同，
    就报出来，并给出按实际脚号写好的一行可直接替换。"""
    import re
    out = []
    norm = lambda x: re.sub(r"[\s_\-]", "", x).upper()
    seqs = re.findall(r"[A-Za-z0-9_+\-#]+(?:\s*[/、]\s*[A-Za-z0-9_+\-#]+){2,}", spec.description or "")
    for ref, ps in sorted(pins.items()):
        if not ref.upper().startswith(CONNECTOR) or len(ps) < 3:
            continue
        order = [net for _, net in connector_pinout(ps)]
        names = {norm(n): n for n in order}
        for seq in seqs:
            toks = [t.strip() for t in re.split(r"[/、]", seq) if t.strip()]
            if len(toks) < 3 or not all(norm(t) in names for t in toks):
                continue
            actual = [n for n in order if norm(n) in {norm(t) for t in toks}]
            if [norm(t) for t in toks] != [norm(n) for n in actual]:
                fixed = "、".join(f"{k} {n}" for k, n in connector_pinout(ps))
                out.append({"level": "warn", "code": "L13", "message": f"描述里的 {ref} 线序「{seq}」与网络不符，按脚号实际为：{fixed}；请改描述（以 nets 为准）"})
    return out


MUST_CONNECT = re.compile(r"^(?:[ADP]?(?:GND|VSS|VCC|VDD|VBUS|VIN)(?:[A-Z]{0,2}|[_\-]?\d+[A-Z]?|[_\-].*)?|CC[12]?)$", re.I)


# Pin pairs are read from the native symbol only for verified high-speed hub SKUs.
USB_HUB_SYMBOLS = {"C9359", "C633333", "C633335", "C220747"}


def _usb_connector_after_resistor(spec, geometry, pin_nets, net, polarity):
    """One actual two-pad resistor and a verified port data pin on its other side."""
    from .netclass import net_kind
    result = {}
    for end in spec.nets[net]:
        ref,num = end.split(".")
        if re.fullmatch(r"R[0-9]+",ref,re.I) is None or ref not in geometry:
            continue
        numbers = {str(p["pinNumber"]) for p in geometry[ref]["pins"]}
        if len(numbers)!=2 or num not in numbers:
            continue
        other, = numbers-{num}
        mate = pin_nets.get(f"{ref}.{other}")
        if mate is None or mate==net or net_kind(mate,spec.net_props)!="signal":
            continue
        for pin in spec.nets[mate]:
            port,number = pin.split(".")
            if re.fullmatch(r"(?:J|H|USB|CN|CON|P)[0-9]+",port,re.I) is None or port not in geometry:
                continue
            for p in geometry[port]["pins"]:
                if str(p["pinNumber"])!=number:
                    continue
                name = p["pinName"].upper()
                pattern = r"(?:D\+|DP[12]?)" if polarity=="P" else r"(?:D-|D[MN][12]?)"
                if re.fullmatch(pattern,name):
                    result.setdefault((port,mate),set()).add(pin)
    return result


def _usb_pair_warnings(spec, part, symbol, pin_nets, geometry):
    if part.lcsc not in USB_HUB_SYMBOLS:
        return []
    buses = {}
    for pin in symbol:
        pattern = r"D([PM])(U|[1-4])" if part.lcsc == "C9359" else r"USBD([PM])_(UP|DN[1-4])"
        for name in pin["pinName"].split("/"):
            match = re.fullmatch(pattern, name.strip())
            if match:
                polarity, port = match.groups()
                buses.setdefault(port, {})[polarity] = str(pin["pinNumber"])
    declared = {(pair.positive, pair.negative) for pair in spec.differential_pairs}
    warnings = []
    for port, pins in buses.items():
        if set(pins) != {"P", "M"}:
            continue
        ends = [f"{part.ref}.{pins[side]}" for side in ("P", "M")]
        pair = tuple(pin_nets.get(end) for end in ends)
        if None in pair or pair[0] == pair[1]:
            continue
        pos = _usb_connector_after_resistor(spec,geometry,pin_nets,pair[0],"P")
        neg = _usb_connector_after_resistor(spec,geometry,pin_nets,pair[1],"M")
        for (jp,pnet),p_pins in pos.items():
            for (jn,nnet),n_pins in neg.items():
                if jp==jn and pnet!=nnet and (pnet,nnet) not in declared:
                    terminals = sorted(p_pins)+sorted(n_pins)
                    check = "分别量可翻转接口的两种插向。" if len(p_pins)>1 and len(n_pins)>1 else "量该端口的实际通道。"
                    warnings.append({"level":"warn","code":"L22","pins":terminals,
                        "message":f"{part.ref} {port} 经串阻后的 {jp} 连接器侧 {pnet}/{nnet} 尚未声明受控差分段。"
                                  f"覆盖焊盘 {', '.join(terminals)}。{check}"})
        if pair in declared:
            continue
        warnings.append({"level": "warn", "code": "L22", "pins": ends,
                         "message": f"高速 USB {part.ref} {port} 的 D+/D− 分别接 {pair[0]} / {pair[1]}。"
                         "请在 pcb.routing.differentialPairs 按极性声明这一段，串阻两侧与 Type-C 两种插向分别沿成板铜线核对。"})
    return warnings


def _external_fe_supply(spec, part, symbol, pin_nets, geometry):
    # FE1.1s Rev. B SSOP-28, p.8: leave VDD5 open when VD33F is externally supplied.
    vdd5 = f"{part.ref}.20"
    if part.lcsc != "C9359" or vdd5 not in spec.no_connect:
        return set()
    names = {str(pin["pinNumber"]): pin["pinName"] for pin in symbol}
    if names.get("20") != "VDD5" or names.get("21") != "VD33F":
        return set()
    rail = pin_nets.get(f"{part.ref}.21")
    if rail is None:
        return set()
    props = spec.net_props.get(rail, {})
    source = props.get("source")
    if source == part.ref or props.get("voltageV") != 3.3:
        return set()
    outputs = {str(pin["pinNumber"]) for pin in geometry.get(source, {}).get("pins", [])
               if pin.get("pinName") in {"OUT", "VOUT", "VO"}}
    if any(f"{source}.{n}" in spec.nets[rail] for n in outputs):
        return {vdd5}
    return set()


def _fault_sink_polarity(spec, geom, pin_nets):
    """Read the actual diode between an active-low status output and hub OC input."""
    from ..circuits import diode_pin_numbers
    from .power import LOAD_SWITCH_MODELS
    sinks, monitors, diodes = {}, {}, []
    for part in spec.parts:
        names = {str(p["pinNumber"]):p["pinName"] for p in geom.get(part.ref, {}).get("pins", [])}
        for number, name in names.items():
            end = f"{part.ref}.{number}"
            if end not in pin_nets:
                continue
            if part.lcsc in LOAD_SWITCH_MODELS and re.fullmatch(r"(?:#(?:FAULT|OC)[12]?|(?:FAULT|OC)[12]?(?:#|_N))", name):
                sinks.setdefault(pin_nets[end], []).append(end)
            if part.lcsc in USB_HUB_SYMBOLS and re.fullmatch(r"OVCJ|OCS_N[1-4]", name):
                monitors.setdefault(pin_nets[end], []).append(end)
        diode = diode_pin_numbers(names)
        if diode:
            diodes.append(tuple(f"{part.ref}.{n}" for n in diode))
    findings = []
    for anode, cathode in diodes:
        an, ca = pin_nets.get(anode), pin_nets.get(cathode)
        if an != ca and an in sinks and ca in monitors:
            sn, mn = sorted(sinks[an]), sorted(monitors[ca])
            findings.append({"level":"warn","code":"L23","pins":[*sn,anode,cathode,*mn],
                             "message":f"{', '.join(sn)} 拉低时，阳极 {anode} 接 {an}、阴极 {cathode} 接 {ca}，"
                                       f"这条二极管支路反偏，不能将 {', '.join(mn)} 拉低。"
                                       "按接收端上拉到故障输出的电流方向复核，另算 VOL、二极管压降和 VIL。"})
    return findings


def floating_pins(spec: DesignSpec, geom: dict) -> list[dict]:
    """画图前用符号核对必接引脚、普通悬空及 noConnect 中的实际脚号。"""
    pin_nets = {e: net for net, ends in spec.nets.items() for e in ends}
    warnings = _fault_sink_polarity(spec, geom, pin_nets)
    bad, rest, unknown_nc, unknown_wired = [], [], [], []
    by_ref = spec.pins_by_ref()
    for p in spec.parts:
        sym = [q for q in (geom.get(p.ref) or {}).get("pins") or []]
        warnings.extend(_usb_pair_warnings(spec, p, sym, pin_nets, geom))
        intentional = _external_fe_supply(spec, p, sym, pin_nets, geom)
        pin_numbers = {str(q["pinNumber"]) for q in sym}
        if pin_numbers:
            unknown_nc.extend(sorted(e for e in spec.no_connect
                                     if e.startswith(f"{p.ref}.") and e.split(".", 1)[1] not in pin_numbers))
            unknown_wired.extend(f"{p.ref}.{n}" for n in sorted(by_ref[p.ref].keys() - pin_numbers))
        for q in sym:
            pin = f"{p.ref}.{q['pinNumber']}"
            if pin in pin_nets or pin in intentional:
                continue
            name = str(q.get("pinName") or "")
            label = f"{pin}（{name}）" if name and name != str(q["pinNumber"]) else pin
            if len(sym) == 2 or MUST_CONNECT.fullmatch(name):
                if p.lcsc == "C9359" and pin == f"{p.ref}.20" and pin in spec.no_connect:
                    rail = pin_nets.get(f"{p.ref}.21")
                    props = spec.net_props.get(rail, {})
                    label += (f"：外供模式的 {p.ref}.21 实际网络 {rail}，"
                              f"voltageV={props.get('voltageV')}、source={props.get('source')}。"
                              "核对生成的规格：这一路应由实际相连的外部 3.3 V 稳压器输出供电")
                bad.append(label)
            elif pin not in spec.no_connect:
                rest.append(label)
    out = []
    if unknown_nc:
        out.append({"level": "error", "code": "L19", "pins": unknown_nc,
                    "message": f"noConnect 写了符号中不存在的脚号：{'、'.join(unknown_nc)}；请按实际型号和封装核对"})
    if unknown_wired:
        out.append({"level": "error", "code": "L20", "pins": unknown_wired,
                    "message": f"nets 写了符号中不存在的脚号：{'、'.join(unknown_wired)}；请按实际型号和封装核对"})
    if bad:
        out.append({"level": "error", "code": "L15", "pins": bad,
                    "message": f"必须接的引脚没有写进 nets：{'、'.join(bad)}（两端器件的引脚、电源 / 地 / CC 引脚）"})
    if rest:
        out.append({"level": "warn", "code": "L16", "pins": rest,
                    "message": f"未接的引脚 {len(rest)} 个：{'、'.join(rest[:12])}{' 等' if len(rest) > 12 else ''}"
                               "；有意不接的写进 noConnect，否则补上连接（完整列表见本步输出 pins）"})
    # A flow-through ESD array can put the receptacle on a third pair of nets.
    # Trace the connector's actual four contacts independently of the controller SKU.
    if spec.copper_layers in (4,6) or spec.differential_pairs:
        from .netclass import net_kind
        declared = {(p.positive, p.negative) for p in spec.differential_pairs}
        reported = {frozenset(x["pins"]) for x in warnings if x["code"] == "L22"}
        for ref, sym in geom.items():
            labels = {str(q["pinNumber"]): q["pinName"].strip().upper() for q in sym["pins"]}
            contacts = ("A6","B6","A7","B7")
            if not all(re.fullmatch(r"D(?:P[12]?|\+)" if k.endswith("6") else r"D(?:[MN][12]?|-)", labels.get(k,"")) for k in contacts):
                continue
            ends = [f"{ref}.{k}" for k in contacts]
            rails = [pin_nets.get(e) for e in ends]
            if any(n is None for n in rails) or rails[0] != rails[1] or rails[2] != rails[3]:
                continue
            pos, neg = rails[0], rails[2]
            if pos == neg or any(net_kind(n,spec.net_props) != "signal" for n in (pos,neg)):
                continue
            if (pos,neg) not in declared and frozenset(ends) not in reported:
                warnings.append({"level":"warn","code":"L22","pins":ends,
                    "message":f"{ref} 的 USB-C 数据入口 {pos}/{neg} 尚未纳入已声明的差分区段。"
                              "按实际 USB 速率复核两种插向，从四个实际接点量到保护器另一侧或串阻；"
                              "其他区段通过不能覆盖这段入口。"})
    return out + warnings


def summarize(items: list[dict]) -> str:
    c = {k: sum(1 for i in items if i["level"] == k) for k in ("error", "warn", "info")}
    return f"错误 {c['error']}、建议 {c['warn']}、提示 {c['info']}"
