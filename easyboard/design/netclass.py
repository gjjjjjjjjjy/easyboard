"""网络电气属性与线宽。

规格可选 netProps 给网络写属性（缺省按网络名推断）：
  "netProps": {"5V": {"kind": "power", "currentMa": 500, "pour": true},
               "3V3": {"kind": "power", "currentMa": 300},
               "AGND": {"kind": "ground", "domain": "analog"}}
kind：power / ground / signal。currentMa：最大持续电流。pour：在该网络焊盘覆盖的区域单独铺铜。

电源线宽 = max(电源下限, IPC-2221 所需宽度 × 1.5, 经验值 1 mm/A)；信号线宽 = max(信号下限, IPC-2221 × 1.5)。
IPC-2221 只按温升给出最小宽度，不考虑压降与余量；电源线另按常用的保守经验值「1 oz 铜约 1 mm 每安培」取宽，
结果向上取整到 1 mil。IPC-2221 外层：
  A[mil²] = (I / (0.048 · ΔT^0.44))^(1/0.725)，W[mil] = A / (1.378 · 铜厚oz)，ΔT 取 10 °C，铜厚 1 oz。
单位 mil（1 mm = 39.37 mil）。
"""
from __future__ import annotations

import math

from .sch_layout import is_ground, is_power
from .spec import DesignSpec

MIN_WIDTH = {"signal": 8.0, "power": 15.0}   # 0.2 mm / 0.38 mm；信号线宽可由用户选 8 或 10 mil 等，最低 8 mil
MAX_WIDTH = 60.0                              # 1.5 mm，超出时提示改用铺铜
MIL_PER_AMP = 1 / 0.0254                      # 经验值 1 mm/A ≈ 39.4 mil/A（1 oz 铜）
POUR_CURRENT_MA = 1000                        # 电源网络电流达到此值时铺局部铜皮（见 design/power.py E2）


def ipc2221_width(current_ma: float, rise_c: float = 10, copper_oz: float = 1, external: bool = True) -> float:
    k = 0.048 if external else 0.024
    area = (current_ma / 1000 / (k * rise_c ** 0.44)) ** (1 / 0.725)
    return area / (1.378 * copper_oz)


def reference_ground(spec: DesignSpec) -> str | None:
    if spec.copper_layers == 2:
        return next((net for net in spec.nets if is_ground(net)), None)
    grounds = [net for net in spec.nets if is_ground(net)]
    if len(grounds) == 1:
        return grounds[0]
    return next((net for net in grounds if net == "GND"), None)


def net_kind(net: str, props: dict) -> str:
    """规格中的显式 kind 优先于名字推断。"""
    if "kind" in props.get(net, {}):
        return props[net]["kind"]
    return "ground" if is_ground(net) else "power" if is_power(net) else "signal"


def net_props(spec: DesignSpec, signal_width: float | None = None) -> dict[str, dict]:
    """每个网络的属性：kind、currentMa、widthMil、pour、domain、依据。"""
    out = {}
    given = spec.net_props
    sig = float(signal_width or spec.routing.get("signalWidthMil") or MIN_WIDTH["signal"])
    if sig < MIN_WIDTH["signal"]:
        raise ValueError(f"信号线宽 {sig:g} mil 低于最低 {MIN_WIDTH['signal']:g} mil")
    for net in spec.nets:
        g = given.get(net, {})
        kind = net_kind(net, given)
        cur = float(g.get("currentMa", 0) or 0)
        p = {"kind": kind, "currentMa": cur, "domain": g.get("domain")}
        if g.get("topOnly"):
            p["topOnly"] = True
        if kind != "ground":
            floor = MIN_WIDTH["power"] if kind == "power" else sig
            ipc = ipc2221_width(cur) * 1.5 if cur else 0
            rule = cur / 1000 * MIL_PER_AMP if (cur and kind == "power") else 0
            cands = {"下限": floor, "IPC-2221×1.5": ipc, "1 mm/A 经验值": rule}
            src = max(cands, key=cands.get)
            width = float(math.ceil(cands[src]))
            if "widthMil" in g:
                width, src = float(g["widthMil"]), "规格指定"
            p["widthMil"] = min(width, MAX_WIDTH)
            p["basis"] = (f"{cur:.0f} mA：IPC-2221（外层 1 oz、温升 10 °C）需 {ipc2221_width(cur):.1f} mil，×1.5 为 {ipc:.1f} mil"
                          + (f"；1 mm/A 经验值 {rule:.1f} mil" if rule else "") + f"；下限 {floor:.0f} mil；取「{src}」{width:g} mil"
                          if cur else f"未给电流，取{'电源下限' if kind == 'power' else '所选信号线宽'} {floor:g} mil")
            if width > MAX_WIDTH:
                p["note"] = "所需线宽超过 1.5 mm，建议改为铺铜"
        p["pour"] = bool(g.get("pour", kind == "power" and cur >= POUR_CURRENT_MA))
        out[net] = p
    return out


def routing_phase(prop: dict) -> int:
    """同一组优先级用于脚本直连与引擎网络类。布局阶段已经给电源与回流留位。"""
    priority = prop.get("priority")
    if priority == "crystal":
        return 0
    if priority in ("usb", "highSpeed"):
        return 1
    if priority == "power":
        return 3
    if prop.get("kind") in ("power", "ground"):
        return 4
    return 2


def width_classes(props: dict[str, dict], skip: set[str]) -> list[dict]:
    """按信号优先级、可用层与线宽分组。引擎只接收干线宽度，短引线由出线端单独设计。"""
    groups = {}
    for n, p in props.items():
        if n in skip or "widthMil" not in p:
            continue
        scope = "top" if p.get("topOnly") else "outer" if p.get("outerOnly") else ""
        groups.setdefault((routing_phase(p), -p["widthMil"], scope), []).append(n)
    classes, used = [], set()
    for phase, neg, scope in sorted(groups):
        w = -neg
        name = f"W{w:g}" + (f"-{scope}" if scope else "")
        if name in used:
            name += f"-p{phase}"
        used.add(name)
        c = {"name": name, "nets": sorted(groups[phase, neg, scope]), "width": w,
             "neck": w, "widths": [w], "priority": 100 - len(classes)}
        if scope:
            c[scope + "Only"] = True
        classes.append(c)
    return classes


def mark_outer_only(props: dict[str, dict], stack: dict) -> list[str]:
    """有内层信号层（六层、八层）时：写了 currentMa 的网络，若按它的线宽放在内层承载不了该电流（内层铜薄、散热差，
    IPC-2221 内层 k 减半），标 outerOnly，布线引擎只让它走外层。返回被限定的网络。四层板内层都是整板地，不受影响。"""
    from .power import width_capacity_ma
    if not stack.get("innerSignal"):
        return []
    oz = stack.get("innerCopperOz") or 0.5
    out = []
    for n, p in props.items():
        cur, w = p.get("currentMa"), p.get("widthMil")
        if p.get("kind") == "ground" or not cur or not w:
            continue
        cap = width_capacity_ma(w, copper_oz=oz, external=False)
        if cap < float(cur):
            p["outerOnly"] = True
            p["basis"] = (p.get("basis") or "") + f"；放在内层（{oz:g} oz）只能承载约 {cap:.0f} mA，限走外层"
            out.append(n)
    return sorted(out)


def pcb_net_props(spec: DesignSpec | None, pads: dict, props: dict[str, dict], signal_width: float = MIN_WIDTH["signal"]) -> dict[str, dict]:
    """按焊盘把规格网络映射到 PCB 上的网络名。原理图中两端点的本地网络用导线直连、不放标签，
    导入 PCB 后网络名由编辑器自动生成（不等于规格里的名字），线宽与布线都要按 PCB 网络名给出。
    返回以 PCB 网络名为键的属性（含 specNet）；规格中找不到的 PCB 网络按信号处理。"""
    pin_net = {f"{r}.{p['num']}": p["net"] for r, c in pads.items() for p in c["pads"]}
    out: dict[str, dict] = {}
    for net, ends in (spec.nets.items() if spec else []):
        names = sorted({pin_net[e] for e in ends if pin_net.get(e)})
        for n in names:
            out[n] = {**props[net], "specNet": net}
    sig = min((p["widthMil"] for p in props.values() if p["kind"] == "signal" and "widthMil" in p), default=signal_width)
    for n in sorted(set(pin_net.values()) - set(out)):
        if n:
            kind = "ground" if is_ground(n) else "power" if is_power(n) else "signal"
            out[n] = {"kind": kind, "currentMa": 0, "widthMil": sig if kind == "signal" else MIN_WIDTH["power"],
                      "specNet": None, "basis": "规格中没有该网络，按名称推断", "pour": False}
            if kind == "ground":
                out[n].pop("widthMil")
    return out
