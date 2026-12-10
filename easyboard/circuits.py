"""基本电路模板：按参数计算元件值，生成器件、网络与功能块，写入设计规格。

模型只需选模板、给几个参数；数值计算、选型（已核对的立创基础库器件）、引脚连接由程序完成，换模型结果相同。
所有器件编号均已用 `easyboard parts` / `easyboard pins` 核对（2026-12-06）。电阻、晶振负载电容的编号查常用器件表
（library.py，`easyboard common`）；表里没有的阻值按厚声命名规则给出型号并列为待核对。

模板：led、pullup、pulldown、button、reset、crystal、divider、nmos-switch、regulator，以及下文的降压、接口与防护模板。
电源（regulator）按输入电压范围、输出电压、电流与散热自动在线性稳压器与降压芯片之间选择，见 choose_regulator。
"""
from __future__ import annotations

import math

# ---------------------------------------------------------------- 已核对器件 ----
R0402 = {100: "C25076", 1000: "C11702", 2200: "C25879", 4700: "C25900", 5100: "C25905", 10000: "C25744"}
C0402 = {20e-12: "C1554", 22e-12: "C1555", 10e-9: "C15195", 100e-9: "C1525", 1e-6: "C52923"}
C_BULK = {10e-6: "C15850", 22e-6: "C45783"}          # 0805
LED_RED = "C2286"            # KT-0603R，1 = A，2 = K，Vf 1.8–2.4 V，20 mA
NMOS = "C20917"              # AO3400A SOT-23，1 = G，2 = S，3 = D，30 V 5.7 A
SCHOTTKY = "C2480"           # SS14 SMA，1 = K，2 = A，40 V 1 A
BUTTON = "C318884"           # TS-1187A 5.1×5.1 mm，1 / 2 与 3 / 4 两组（按符号 A B / C D）
XTAL_8M = ("C12674", 20e-12)  # 8 MHz HC-49S-SMD，负载电容 20 pF，1 / 2 为晶体两端

# 稳压器（立创参数）：vin_max V、imax A、压差 (V, @A)、封装热阻估算 θJA °C/W、引脚
# θJA：SOT-223 取 TI LM1117 手册最小焊盘 136 °C/W；SOT-23 类取 250 °C/W（经验值，小板最小焊盘），见知识库 THM-02、THM-03
REGULATORS = {
    "XC6206P332MR": {"lcsc": "C5446", "kind": "ldo", "vout": 3.3, "vin_max": 6.0, "imax": 0.2, "dropout": None, "theta": 250,
                     "pins": {"in": "3", "out": "2", "gnd": "1"}, "basic": True},
    "ME6211C33M5G-N": {"lcsc": "C82942", "kind": "ldo", "vout": 3.3, "vin_max": 6.0, "imax": 0.5, "dropout": (0.12, 0.1), "theta": 250,
                       "pins": {"in": "1", "gnd": "2", "en": "3", "out": "5"}, "basic": False},
    "AP2112K-3.3TRG1": {"lcsc": "C51118", "kind": "ldo", "vout": 3.3, "vin_max": 6.0, "imax": 0.6, "dropout": (0.25, 0.6), "theta": 250,
                        "pins": {"in": "1", "gnd": "2", "en": "3", "out": "5"}, "basic": False},
    "RT9013-33GB": {"lcsc": "C47773", "kind": "ldo", "vout": 3.3, "vin_max": 5.5, "imax": 0.5, "dropout": (0.4, 0.5), "theta": 250,
                    "pins": {"in": "1", "gnd": "2", "en": "3", "out": "5"}, "basic": False},
    "AMS1117-3.3": {"lcsc": "C6186", "kind": "ldo", "vout": 3.3, "vin_max": 15.0, "imax": 1.0, "dropout": (1.1, 0.8), "theta": 136,
                    "pins": {"in": "3", "out": "2", "gnd": "1"}, "basic": True, "bipolar": True},
    "SY8089AAAC": {"lcsc": "C78988", "kind": "buck", "vin_min": 2.7, "vin_max": 5.5, "imax": 2.0,
                   "pins": {"en": "1", "gnd": "2", "lx": "3", "in": "4", "fb": "5"}},
    "TPS54202DDCR": {"lcsc": "C191884", "kind": "buck", "vin_min": 4.5, "vin_max": 28.0, "imax": 2.0,
                     "pins": {"gnd": "1", "sw": "2", "in": "3", "fb": "4", "en": "5", "bst": "6"}},
    "TPS563201DDCR": {"lcsc": "C116592", "kind": "buck", "vin_min": 4.5, "vin_max": 17.0, "imax": 3.0,
                      "pins": {"gnd": "1", "sw": "2", "in": "3", "fb": "4", "en": "5", "bst": "6"}},
}
T_AMBIENT, T_J_LIMIT, MARGIN = 25.0, 100.0, 0.15   # 压差之外再留 0.15 V
PIN_NAMES = {
    "C5446": {"1": "GND", "2": "VOUT", "3": "VIN"}, "C82942": {"1": "VIN", "2": "VSS", "3": "CE", "5": "VOUT"},
    "C51118": {"1": "VIN", "2": "GND", "3": "EN", "5": "VOUT"}, "C47773": {"1": "VIN", "2": "GND", "3": "EN", "5": "VOUT"},
    "C6186": {"1": "GND", "2": "VOUT", "3": "VIN"}, "C78988": {"1": "EN", "2": "GND", "3": "LX", "4": "IN", "5": "FB"},
    "C191884": {"1": "GND", "2": "SW", "3": "VIN", "4": "FB", "5": "EN", "6": "BOOT"},
    "C116592": {"1": "GND", "2": "SW", "3": "VIN", "4": "VFB", "5": "EN", "6": "VBST"},
    "C8963": {"1": "RO", "2": "RE#", "3": "DE", "4": "DI", "5": "GND", "6": "A", "7": "B", "8": "VCC"},
    "C29981": {"1": "AN", "2": "CAT", "3": "EM", "4": "COL"}, "C2757850": {"2": "VDD", "3": "SCL", "4": "SDA", "5": "GND"},
    "C20917": {"1": "G", "2": "S", "3": "D"},
}


def choose_regulator(vin: float, vout: float, iout_ma: float, vin_min: float | None = None, ta: float = T_AMBIENT) -> dict:
    """在线性稳压器与降压芯片之间选。
    线性：Vin 上限 ≤ 器件耐压；额定电流 ≥ 1.5 × Iout；最低输入 − Vout ≥ 压差（按电流折算）+ 0.15 V；结温 = Ta + (Vin − Vout)·I·θJA ≤ 100 °C。
    满足的器件里优先基础库，其次额定电流小的（静态电流与成本通常更低）。都不满足时选降压芯片（输入范围覆盖、额定电流 ≥ 1.5 × Iout）。
    返回 {choice, kind, reasons: [每个候选的判断]}。"""
    vin_min = vin_min if vin_min is not None else vin * 0.9
    i = iout_ma / 1000
    reasons, ok = [], []
    for name, r in REGULATORS.items():
        if r["kind"] != "ldo" or abs(r["vout"] - vout) > 0.05:
            continue
        why = []
        if vin > r["vin_max"]:
            why.append(f"输入 {vin:g} V 超过耐压 {r['vin_max']:g} V")
        if r["imax"] < 1.5 * i:
            why.append(f"额定 {r['imax'] * 1000:.0f} mA < 1.5 × {iout_ma:.0f} mA")
        if r["dropout"]:
            # CMOS 低压差稳压器压差随电流近似线性；双极型（AMS1117 等）小电流时压差也接近手册值，不折算
            need = (r["dropout"][0] if r.get("bipolar") else r["dropout"][0] * min(1.0, i / r["dropout"][1])) + MARGIN
        else:
            need = 0.5  # 手册未给压差：按 0.5 V 保守估
        if vin_min - vout < need:
            why.append(f"最低输入 {vin_min:g} V 时余量 {vin_min - vout:.2f} V < 需要 {need:.2f} V")
        tj = ta + (vin - vout) * i * r["theta"]
        if tj > T_J_LIMIT:
            why.append(f"功耗 {(vin - vout) * i:.2f} W，结温约 {tj:.0f} °C > {T_J_LIMIT:g} °C")
        reasons.append(f"{name}：" + ("可用" if not why else "；".join(why)))
        if not why:
            ok.append((not r.get("basic"), r["imax"], name))
    if ok:
        name = min(ok)[2]
        return {"choice": name, "kind": "ldo", "reasons": reasons}
    for name, r in REGULATORS.items():
        if r["kind"] == "buck" and r["vin_min"] <= vin_min and vin <= r["vin_max"] and r["imax"] >= 1.5 * i:
            reasons.append(f"{name}：降压，输入 {r['vin_min']:g}–{r['vin_max']:g} V，{r['imax']:g} A")
            return {"choice": name, "kind": "buck", "reasons": reasons}
    return {"choice": None, "kind": None, "reasons": reasons + ["没有合适的器件，需扩充候选"]}


# ---------------------------------------------------------------- 计算 ----
E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]


def e24(x: float, up: bool = True) -> float:
    """取 E24 标准值：up=True 取不小于 x 的最小值，否则取最近值。"""
    dec = 10 ** math.floor(math.log10(x))
    vals = [v * dec for v in E24] + [10 * dec]
    if up:
        return round(min(v for v in vals if v >= x * 0.999), 6)
    return round(min(vals, key=lambda v: abs(v - x)), 6)


def uniroyal_code(ohm: float) -> str:
    """厚声（UNI-ROYAL）阻值代码：≥ 100 Ω 为三位有效数字 + 零的个数（4.7 kΩ → 4701）；10–99 Ω 为三位 + J（47 Ω → 470J）；
    1–9.9 Ω 为三位 + K（4.7 Ω → 470K）；0 Ω 为 0000。"""
    if ohm == 0:
        return "0000"
    if ohm < 10:
        return f"{round(ohm * 100):03d}K"
    if ohm < 100:
        return f"{round(ohm * 10):03d}J"
    exp, m = 0, ohm
    while m >= 999.5:
        m, exp = m / 10, exp + 1
    return f"{round(m):03d}{exp}"


def resistor(ohm: float, package: str | None = None) -> dict:
    """电阻：先查常用器件表（已核对）；不指定封装时 0402 / 0603 中基础库优先（见 library.resistor）。
    表里没有时按厚声命名规则给型号，列为待核对。"""
    from . import library
    got = library.resistor(ohm, package)
    if got:
        return {"lcsc": got["lcsc"], "package": got["package"]}
    package = package or "0402"
    series = {"0402": "0402WGF{}TCE", "0603": "0603WAF{}T5E", "0805": "0805W8F{}T5E", "1206": "1206W4F{}T5E"}
    mpn = series.get(package, "{}").format(uniroyal_code(ohm))
    return {"lcsc": None, "mpn": mpn, "package": package,
            "todo": f"{_fmt(ohm, 'Ω')} {package} 电阻不在常用器件表，运行 easyboard parts 核对 {mpn}（或改用表里相近的值）"}


def r0402(ohm: float) -> dict:
    """小封装电阻（0402 / 0603，基础库优先）。"""
    return resistor(ohm)


def _fmt(v: float, unit: str) -> str:
    for k, s in ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if abs(v) >= k:
            return f"{v / k:g}{s}{unit}"
    return f"{v:g}{unit}"


# ---------------------------------------------------------------- 模板 ----
class Fragment:
    def __init__(self, spec: dict, block: str):
        self.spec, self.block = spec, block
        self.parts, self.nets, self.notes, self.todo, self.net_props, self.pin_names = [], {}, [], [], {}, {}

    def ref(self, prefix: str) -> str:
        used = {p["ref"] for p in self.spec.get("parts", [])} | {p["ref"] for p in self.parts}
        n = 1
        while f"{prefix}{n}" in used:
            n += 1
        return f"{prefix}{n}"

    def part(self, prefix: str, lcsc: str | None, value: str = "", todo: str | None = None, **extra) -> str:
        r = self.ref(prefix)
        item = {"ref": r, "lcsc": lcsc or "C0"}
        if lcsc in PIN_NAMES and prefix in ("U", "Q"):
            self.pin_names[r] = dict(PIN_NAMES[lcsc])
        if todo:
            self.todo.append(f"{r}：{todo}")
        self.parts.append(item)
        if value:
            self.notes.append(f"{r} = {value}")
        return r

    def net(self, name: str, *pins: str) -> None:
        self.nets.setdefault(name, [])
        self.nets[name] += [p for p in pins if p not in self.nets[name]]

    def unique_net(self, base: str) -> str:
        used = set(self.spec.get("nets", {})) | set(self.nets)
        if base not in used:
            return base
        n = 2
        while f"{base}{n}" in used:
            n += 1
        return f"{base}{n}"


def _ground(spec: dict) -> str:
    return next((n for n in spec.get("nets", {}) if n.upper().startswith(("GND", "VSS"))), "GND")


def t_led(spec, pin: str = "", supply: str = "3V3", vsupply: float = 3.3, current_ma: float = 2.0, active: str = "low", **_):
    """指示灯：R = (V − Vf) / I，Vf 取 2.0 V，向上取 E24。active=low：电源 → LED → R → 引脚（引脚输出低点亮）；
    high：引脚 → R → LED → 地；没有 pin 时为电源指示灯（电源 → LED → R → 地）。"""
    f = Fragment(spec, "指示灯")
    r_val = e24((vsupply - 2.0) / (current_ma / 1000))
    led = f.part("LED", LED_RED)
    rv = r0402(r_val)
    res = f.part("R", rv["lcsc"], _fmt(r_val, "Ω"), todo=rv.get("todo"))
    k = f.unique_net("LED_K")
    gnd = _ground(spec)
    if not pin or active == "low":
        f.net(supply, f"{led}.1")
        f.net(k, f"{led}.2", f"{res}.1")
        f.net(gnd if not pin else f.unique_net("LED_DRV"), f"{res}.2", *([pin] if pin else []))
    else:
        f.net(f.unique_net("LED_DRV"), pin, f"{res}.1")
        f.net(k, f"{res}.2", f"{led}.1")
        f.net(gnd, f"{led}.2")
    i = (vsupply - 2.0) / r_val
    f.notes.append(f"电流 ({vsupply:g} − 2.0) / {_fmt(r_val, 'Ω')} ≈ {i * 1000:.1f} mA，电阻功耗 {i * i * r_val * 1000:.2f} mW")
    return f


def t_pull(spec, pin: str, supply: str = "3V3", value: float = 10000, kind: str = "up", **_):
    """上拉 / 下拉：通用 10 kΩ；I²C 100 kHz 用 4.7 kΩ、400 kHz 用 2.2 kΩ（value=4700 / 2200）。"""
    f = Fragment(spec, "上拉 / 下拉")
    rv = r0402(float(value))
    r = f.part("R", rv["lcsc"], _fmt(float(value), "Ω"), todo=rv.get("todo"))
    sig = f.unique_net(f"{pin.replace('.', '_')}_NET")
    f.net(sig, pin, f"{r}.1")
    f.net(supply if kind == "up" else _ground(spec), f"{r}.2")
    return f


def t_button(spec, pin: str, supply: str = "3V3", internal_pullup: str = "no", debounce: str = "yes", **_):
    """按键：按下接地；外部 10 kΩ 上拉（芯片有内部上拉时可省）；100 nF 消抖，τ = 10 kΩ × 100 nF = 1 ms。"""
    f = Fragment(spec, "按键")
    sw = f.part("SW", BUTTON)
    sig = f.unique_net("BTN")
    f.net(sig, pin, f"{sw}.1")
    f.net(_ground(spec), f"{sw}.3")
    if internal_pullup != "yes":
        r = f.part("R", R0402[10000], "10kΩ")
        f.net(sig, f"{r}.1")
        f.net(supply, f"{r}.2")
    if debounce == "yes":
        c = f.part("C", C0402[100e-9], "100nF")
        f.net(sig, f"{c}.1")
        f.net(_ground(spec), f"{c}.2")
        f.notes.append("消抖时间常数 10 kΩ × 100 nF = 1 ms")
    return f


def t_reset(spec, pin: str, supply: str = "3V3", button: str = "yes", **_):
    """复位：10 kΩ 上拉 + 100 nF 到地（上电延时约 1 ms），可选复位按键。"""
    f = Fragment(spec, "复位")
    sig = f.unique_net("NRST")
    r = f.part("R", R0402[10000], "10kΩ")
    c = f.part("C", C0402[100e-9], "100nF")
    f.net(sig, pin, f"{r}.1", f"{c}.1")
    f.net(supply, f"{r}.2")
    f.net(_ground(spec), f"{c}.2")
    if button == "yes":
        sw = f.part("SW", BUTTON)
        f.net(sig, f"{sw}.1")
        f.net(_ground(spec), f"{sw}.3")
    return f


def t_crystal(spec, pin_in: str, pin_out: str, stray_pf: float = 4.0, **_):
    """无源晶振：两只负载电容 C = 2 × (CL − C杂散)，CL 取自晶振参数（8 MHz C12674：20 pF），杂散取 4 pF，取最近 E24。"""
    f = Fragment(spec, "晶振")
    lcsc, cl = XTAL_8M
    x = f.part("X", lcsc, "8MHz")
    c_val = 2 * (cl - stray_pf * 1e-12)
    from . import library
    pick = library.nearest("C", c_val, package="0402", dielectric="C0G")
    c_std, c_code = (pick["value"], pick["lcsc"]) if pick else (22e-12, C0402[22e-12])
    c1 = f.part("C", c_code, _fmt(c_std, "F"))
    c2 = f.part("C", c_code, _fmt(c_std, "F"))
    n1, n2 = f.unique_net("OSC_IN"), f.unique_net("OSC_OUT")
    f.net(n1, pin_in, f"{x}.1", f"{c1}.1")
    f.net(n2, pin_out, f"{x}.2", f"{c2}.1")
    f.net(_ground(spec), f"{c1}.2", f"{c2}.2")
    f.notes.append(f"负载电容 2 × ({cl * 1e12:g} − {stray_pf:g}) pF = {c_val * 1e12:.0f} pF，取常用器件表中最近的 C0G {_fmt(c_std, 'F')}；"
                   "晶振尽量靠近芯片，下方不走信号")
    if abs(c_std - c_val) / c_val > 0.1:
        for r in (c1, c2):
            f.todo.append(f"{r}：需约 {c_val * 1e12:.0f} pF，常用器件表最近的是 {_fmt(c_std, 'F')}，用 easyboard parts 核对合适的 0402 C0G 后替换")
    return f


def t_divider(spec, source: str, pin: str, vin_max: float = 5.0, vadc_max: float = 3.0, total_k: float = 100.0, **_):
    """分压采样：比例 k = Vadc / Vin，R1 + R2 ≈ total_k，R2 取 E24 最近值，并联 100 nF 滤波（模数采样保持电容充电）。"""
    f = Fragment(spec, "分压采样")
    k = vadc_max / vin_max
    r2 = e24(total_k * 1000 * k, up=False)
    r1 = e24(r2 * (1 - k) / k)
    v_out = vin_max * r2 / (r1 + r2)
    a, b = r0402(r1), r0402(r2)
    ra = f.part("R", a["lcsc"], _fmt(r1, "Ω"), todo=a.get("todo"))
    rb = f.part("R", b["lcsc"], _fmt(r2, "Ω"), todo=b.get("todo"))
    c = f.part("C", C0402[100e-9], "100nF")
    node = f.unique_net("ADC_DIV")
    f.net(source, f"{ra}.1")
    f.net(node, f"{ra}.2", f"{rb}.1", f"{c}.1", pin)
    f.net(_ground(spec), f"{rb}.2", f"{c}.2")
    f.notes.append(f"R1 {_fmt(r1, 'Ω')}、R2 {_fmt(r2, 'Ω')}：Vin {vin_max:g} V 时采样点 {v_out:.2f} V（≤ {vadc_max:g} V）")
    return f


def t_nmos_switch(spec, pin: str, load_supply: str = "5V", inductive: str = "no", **_):
    """低边开关：AO3400A；栅极串 100 Ω（抑制振铃）、10 kΩ 下拉（上电时保持关断）；感性负载加 SS14 续流二极管。
    负载两端引到排针由用户接（网络 LOAD_P 接电源、LOAD_N 接漏极）。"""
    f = Fragment(spec, "负载开关")
    q = f.part("Q", NMOS)
    rg = f.part("R", R0402[100], "100Ω")
    rpd = f.part("R", R0402[10000], "10kΩ")
    gate, drv, drain = f.unique_net("Q_G"), f.unique_net("Q_DRV"), f.unique_net("LOAD_N")
    f.net(drv, pin, f"{rg}.1")
    f.net(gate, f"{rg}.2", f"{rpd}.1", f"{q}.1")
    f.net(_ground(spec), f"{rpd}.2", f"{q}.2")
    f.net(drain, f"{q}.3")
    if inductive == "yes":
        d = f.part("D", SCHOTTKY)
        f.net(drain, f"{d}.2")
        f.net(load_supply, f"{d}.1")
        f.notes.append("感性负载：SS14 续流二极管阴极接电源、阳极接漏极")
    f.notes.append(f"负载接在 {load_supply} 与 {drain} 之间；AO3400A 30 V / 5.7 A")
    return f


def t_regulator(spec, vin_net: str = "5V", vout_net: str = "3V3", vin: float = 5.0, vin_min: float | None = None,
                vout: float = 3.3, current_ma: float = 300, **_):
    """电源：按 choose_regulator 选线性稳压器或降压芯片。线性稳压器输入、输出各 1 µF（陶瓷电容稳定，CMOS 低压差稳压器推荐值），
    使能脚接输入。降压芯片需电感与反馈分压，按其手册设计，本模板先给出选型与理由。"""
    f = Fragment(spec, "电源")
    sel = choose_regulator(vin, vout, current_ma, vin_min)
    f.notes += sel["reasons"]
    if sel["kind"] != "ldo":
        f.todo.append(f"选型结果为 {sel['choice']}（{sel['kind']}）：降压电路需按手册加电感与反馈分压，模板暂未自动生成")
        return f
    r = REGULATORS[sel["choice"]]
    u = f.part("U", r["lcsc"], sel["choice"])
    cin = f.part("C", C0402[1e-6], "1uF")
    cout = f.part("C", C0402[1e-6], "1uF")
    pins = r["pins"]
    f.net(vin_net, f"{u}.{pins['in']}", f"{cin}.1", *([f"{u}.{pins['en']}"] if "en" in pins else []))
    f.net(vout_net, f"{u}.{pins['out']}", f"{cout}.1")
    f.net(_ground(spec), f"{u}.{pins['gnd']}", f"{cin}.2", f"{cout}.2")
    f.net_props = {vin_net: {"kind": "power", "voltageV": vin}, vout_net: {"kind": "power", "voltageV": vout, "currentMa": current_ma}}
    f.notes.append(f"选用 {sel['choice']}（{r['lcsc']}）")
    return f


TEMPLATES = {"led": t_led, "pullup": lambda s, **k: t_pull(s, kind="up", **k), "pulldown": lambda s, **k: t_pull(s, kind="down", **k),
             "button": t_button, "reset": t_reset, "crystal": t_crystal, "divider": t_divider, "nmos-switch": t_nmos_switch,
             "regulator": t_regulator}
DOCS = {"led": t_led.__doc__, "pullup": t_pull.__doc__, "pulldown": t_pull.__doc__, "button": t_button.__doc__, "reset": t_reset.__doc__,
        "crystal": t_crystal.__doc__, "divider": t_divider.__doc__, "nmos-switch": t_nmos_switch.__doc__, "regulator": t_regulator.__doc__}


def apply(spec: dict, f: Fragment) -> dict:
    """把模板生成的器件、网络、功能块、网络属性并入规格（字典）。"""
    spec.setdefault("parts", []).extend(f.parts)
    nets = spec.setdefault("nets", {})
    for n, pins in f.nets.items():
        nets.setdefault(n, [])
        nets[n] += [p for p in pins if p not in nets[n]]
    blocks = spec.setdefault("blocks", [])
    name = f.block
    while any(b["name"] == name for b in blocks):
        name += "*"
    blocks.append({"name": name, "refs": [p["ref"] for p in f.parts]})
    for n, g in f.net_props.items():
        spec.setdefault("netProps", {}).setdefault(n, {}).update({k: v for k, v in g.items() if k not in spec["netProps"][n]})
    for r, names in f.pin_names.items():
        spec.setdefault("pinNames", {})[r] = names
    return spec


# ---------------------------------------------------------------- 降压、接口与防护（2026-12-06 补充） ----
# 降压芯片参数（手册）：TPS54202 VFB 0.596 V、500 kHz、BOOT–SW 0.1 µF；SY8089 VFB 0.6 V、1.5 MHz、输入 ≥ 10 µF
BUCK = {"TPS54202DDCR": {"vfb": 0.596, "fsw": 500e3, "boot": True, "cin": ("C18791", "10uF 50V 1210")},
        "SY8089AAAC": {"vfb": 0.6, "fsw": 1.5e6, "boot": False, "cin": ("C15850", "10uF 25V 0805")}}
INDUCTORS = [(2.2e-6, 2.7, "C2903010"), (4.7e-6, 2.9, "C5352103"), (10e-6, 3.2, "C6502459"), (22e-6, 2.7, "C52164340")]  # (L, Isat A, 编号)
TERMINAL_2P = "C474881"      # KF301-5.0-2P
PPTC_05A = "C46970786"       # SMD1812P050TF/33，60 V，保持 0.5 A
TVS_28V = "C356769"          # SMBJ28A 单向，1 = A，2 = K
SCHOTTKY_3A = "C8678"        # SS34，1 = K，2 = A
TYPEC = "C165948"            # TYPE-C-31-M-12
USB_ESD = "C7519"            # USBLC6-2SC6：1、6 = I/O1，3、4 = I/O2，2 = GND，5 = VBUS（ST 手册）
RS485 = "C8963"              # SP3485EN：1 RO、2 RE#、3 DE、4 DI、5 GND、6 A、7 B、8 VCC
OPTO = "C29981"              # EL357N：1 AN、2 CAT、3 EM、4 COL
AHT20 = "C2757850"           # 2 VDD、3 SCL、4 SDA、5 GND
SIGNAL_DIODE = "C81598"      # 1N4148W，1 = K，2 = A
RELAY_5V = "C35449"          # SRD-05VDC-SL-C（符号引脚未命名，引脚定义需按手册核对）


def e24_pair(ratio: float, r2_range=(10e3, 100e3)) -> tuple[float, float, float]:
    """分压电阻：在 E24 中找 R1 / R2 使 R1 / R2 最接近 ratio（R2 在给定范围内），返回 (R1, R2, 相对误差)。"""
    best = None
    for dec2 in (1e3, 1e4, 1e5):
        for v2 in E24:
            r2 = v2 * dec2
            if not (r2_range[0] <= r2 <= r2_range[1]):
                continue
            r1 = e24(r2 * ratio, up=False)
            err = (r1 / r2 - ratio) / ratio if ratio else 0
            if best is None or abs(err) < abs(best[2]):
                best = (r1, r2, err)
    return best


def resistor_for_power(ohm: float, watts: float) -> dict:
    """按功耗选封装（按 50 % 降额）：0402 62.5 mW、0603 100 mW、0805 125 mW、1206 250 mW；编号查常用器件表。"""
    for pkg, rating in (("0402", 0.0625), ("0603", 0.1), ("0805", 0.125), ("1206", 0.25)):
        if watts <= rating * 0.5:
            r = resistor(ohm, None if pkg == "0402" else pkg)   # 功耗很小时 0402 / 0603 都行，基础库优先
            if r.get("todo"):
                r["todo"] += f"；功耗 {watts * 1000:.0f} mW，需额定 ≥ {watts * 2000:.0f} mW"
            return r
    return {"lcsc": None, "package": "≥2512", "todo": f"{_fmt(ohm, 'Ω')} 功耗 {watts:.2f} W，需大功率电阻"}


def t_buck(spec, vin_net: str = "VIN", vout_net: str = "5V", vin: float = 24.0, vout: float = 5.0, current_ma: float = 1000,
           chip: str = "", **_):
    """降压电路：按输入选芯片（≤ 5.5 V 用 SY8089，否则 TPS54202），计算反馈分压、电感与电容。
    反馈：Vout = VFB × (1 + R1 / R2)，R1 / R2 在 E24 中取误差最小的一对。
    电感：L = Vout × (Vin − Vout) / (Vin × f × ΔI)，纹波 ΔI 取 40 % 设计电流，取不小于计算值的电感；饱和电流 ≥ 1.3 × (I + ΔI / 2)。
    电容：输入按手册（TPS54202 用 50 V 10 µF，SY8089 ≥ 10 µF）；输出 2 × 22 µF 为常用值，需按手册的环路稳定要求核对；
    TPS54202 的 BOOT–SW 接 0.1 µF；EN 悬空为使能（手册：内部上拉），需欠压锁定时再加分压。"""
    f = Fragment(spec, "降压电源")
    i = current_ma / 1000
    # 输入最高电压：规格里该网络的 voltageV（如输入防护模板按 24 V × 1.2 = 28.8 V 写入）与 vin 取大，再加 5 % 容差
    vmax = max(float(vin), float((spec.get("netProps", {}).get(vin_net) or {}).get("voltageV") or 0)) * 1.05
    fits = [n for n in BUCK if REGULATORS[n]["vin_max"] >= vmax and REGULATORS[n]["vin_min"] <= vin and REGULATORS[n]["imax"] >= i]
    name = chip or (fits[0] if fits else "TPS54202DDCR")
    b, r = BUCK[name], REGULATORS[name]
    if vmax > r["vin_max"] or i > r["imax"]:
        f.todo.append(f"{name} 不满足：输入最高 {vmax:.1f} V（含 5 % 容差）需 ≤ {r['vin_max']:g} V、电流 ≤ {r['imax']:g} A；"
                      + ("电路库里没有耐压足够的降压芯片，24 V 工业电源（+20 %）需选 60 V 级降压芯片" if not fits else f"可改用 {fits[0]}"))
    di = 0.4 * i
    l_calc = vout * (vin - vout) / (vin * b["fsw"] * di)
    isat_need = 1.3 * (i + di / 2)
    ind = next(((L, s, c) for L, s, c in INDUCTORS if L >= l_calc * 0.95 and s >= isat_need), None)
    r1v, r2v, err = e24_pair(vout / b["vfb"] - 1)
    u = f.part("U", r["lcsc"], name)
    lr = f.part("L", ind[2] if ind else None, _fmt(ind[0], "H") if ind else "", todo=None if ind else f"需 ≥ {l_calc * 1e6:.1f} µH、Isat ≥ {isat_need:.1f} A 的电感")
    cin = f.part("C", b["cin"][0], b["cin"][1])
    co1 = f.part("C", C_BULK[22e-6], "22uF")
    co2 = f.part("C", C_BULK[22e-6], "22uF")
    a, bb = r0402(r1v), r0402(r2v)
    r1 = f.part("R", a["lcsc"], _fmt(r1v, "Ω"), todo=a.get("todo"))
    r2 = f.part("R", bb["lcsc"], _fmt(r2v, "Ω"), todo=bb.get("todo"))
    p, gnd = r["pins"], _ground(spec)
    sw, fb = f.unique_net("SW"), f.unique_net("FB")
    f.net(vin_net, f"{u}.{p['in']}", f"{cin}.1")
    f.net(sw, f"{u}.{p.get('lx', p.get('sw'))}", f"{lr}.1")
    f.net(vout_net, f"{lr}.2", f"{co1}.1", f"{co2}.1", f"{r1}.1")
    f.net(fb, f"{u}.{p['fb']}", f"{r1}.2", f"{r2}.1")
    f.net(gnd, f"{u}.{p['gnd']}", f"{cin}.2", f"{co1}.2", f"{co2}.2", f"{r2}.2")
    if name == "SY8089AAAC":
        f.net(vin_net, f"{u}.{p['en']}")          # EN 接输入：上电即工作
    if b["boot"]:
        cb = f.part("C", C0402[100e-9], "100nF")
        f.net(f.unique_net("BOOT"), f"{u}.{p['bst']}", f"{cb}.1")
        f.net(sw, f"{cb}.2")
    f.net_props = {vin_net: {"kind": "power", "voltageV": vin}, vout_net: {"kind": "power", "voltageV": vout, "currentMa": current_ma}}
    f.notes += [f"{name}，开关频率 {b['fsw'] / 1e3:g} kHz，VFB {b['vfb']:g} V",
                f"反馈 R1 {_fmt(r1v, 'Ω')} / R2 {_fmt(r2v, 'Ω')} → Vout {b['vfb'] * (1 + r1v / r2v):.3f} V（误差 {err * 100:+.1f} %）",
                f"电感计算 {l_calc * 1e6:.1f} µH（纹波 {di * 1000:.0f} mA），选 {_fmt(ind[0], 'H') if ind else '—'}，饱和电流需 ≥ {isat_need:.2f} A",
                "布局：输入电容、芯片地、输出电容的回路尽量小；开关节点（SW）铜皮尽量短小；反馈走线远离电感与开关节点"]
    return f


def diode_ends(lcsc: str) -> tuple[str, str] | None:
    """二极管 / TVS 的（阳极脚号，阴极脚号），取自常用器件表的符号脚名（A；K 或 C）。脚名不明确时返回 None。
    同系列不同料号的脚序可能相反（SMBJ24A 1 = K，SMBJ28A 1 = A），所以按脚名找，不按脚号。"""
    from . import library
    pins = next((p.get("pins") or {} for p in library.parts() if p["lcsc"] == lcsc), {})
    return diode_pin_numbers(pins)


def diode_pin_numbers(pins: dict) -> tuple[str, str] | None:
    """Resolve polarity from actual symbol names. Ambiguous labels provide no polarity evidence."""
    a = [n for n, v in pins.items() if str(v).upper() in ("A", "ANODE")]
    k = [n for n, v in pins.items() if str(v).upper() in ("K", "C", "CATHODE")]
    return (a[0], k[0]) if len(a) == 1 and len(k) == 1 else None


def _clamp_v(p: dict) -> float | None:
    import re
    m = re.search(r"钳位电压\s*([\d.]+)\s*V", p.get("spec", ""))
    return float(m[1]) if m else None


def choose_tvs(vin_max: float) -> dict | None:
    """输入 TVS：单向、关断电压 Vrwm ≥ 最高工作电压、符号脚名明确；SMB（600 W）优先，其次 Vrwm 最小（钳位电压也最低）。"""
    from . import library
    cands = [p for p in library.find("TVS") if "双向" not in p.get("spec", "") and (p.get("voltage") or 0) >= vin_max
             and diode_ends(p["lcsc"]) and _clamp_v(p)]
    cands.sort(key=lambda p: ("SMB" not in (p.get("package") or "") and "DO-214AA" not in (p.get("package") or ""), p["voltage"], _clamp_v(p)))
    return cands[0] if cands else None


def t_input_protect(spec, vin_net: str = "VIN", vin: float = 24.0, vin_max: float | None = None, **_):
    """直流输入防护：接线端子 → 自恢复保险丝（0.5 A / 60 V）→ 肖特基防反接 → TVS。
    TVS 的关断电压 Vrwm 必须 ≥ 最高工作电压：vin_max 默认按 vin × 1.2（24 V 工业电源允许 −15 % / +20 %，见 FIO-01），
    从常用器件表选单向、脚名明确的型号；钳位电压写进说明，VIN 上的器件耐压须高于它（lint --parts 的 D04 核对）。
    防反接二极管反向耐压取 ≥ 钳位电压（负向浪涌时它承受反压），从 SS34（40 V）与 SS210（100 V）中选。"""
    f = Fragment(spec, "输入防护")
    vin_max = float(vin_max) if vin_max else round(vin * 1.2, 2)
    tvs = choose_tvs(vin_max)
    j = f.part("J", TERMINAL_2P)
    fu = f.part("F", PPTC_05A, "0.5A")
    gnd = _ground(spec)
    raw, fused = f.unique_net("VIN_RAW"), f.unique_net("VIN_F")
    f.net(raw, f"{j}.1", f"{fu}.1")
    f.net(gnd, f"{j}.2")
    vc = _clamp_v(tvs) if tvs else None
    dcode = SCHOTTKY_3A if not vc or vc <= 40 * 0.8 else "C306853"     # SS210：100 V / 2 A
    dname = "SS34" if dcode == SCHOTTKY_3A else "SS210"
    da, dk = diode_ends(dcode) or ("2", "1")
    d = f.part("D", dcode, dname)
    f.net(fused, f"{fu}.2", f"{d}.{da}")
    f.net(vin_net, f"{d}.{dk}")
    if tvs:
        ta, tk = diode_ends(tvs["lcsc"])
        tv = f.part("D", tvs["lcsc"], tvs["mpn"])
        f.net(vin_net, f"{tv}.{tk}")
        f.net(gnd, f"{tv}.{ta}")
        f.notes.append(f"TVS {tvs['mpn']}：关断电压 {tvs['voltage']:g} V ≥ 最高工作电压 {vin_max:g} V（标称 {vin:g} V）；钳位电压 {vc:g} V，"
                       f"{vin_net} 上的降压芯片、电容、二极管耐压须 ≥ {vc:g} V（lint --parts 的 D04 核对）")
        bucks = [r["vin_max"] for r in REGULATORS.values() if r["kind"] == "buck"]
        if bucks and max(bucks) < vc:
            f.todo.append(f"{tv}：钳位电压 {vc:g} V 高于电路库现有降压芯片的最高输入 {max(bucks):g} V；下游需选耐压 ≥ {vc:g} V 的降压芯片"
                          "（60 V 级），不能改用更低档 TVS（会在正常电压下导通）")
    else:
        f.todo.append(f"常用器件表里没有关断电压 ≥ {vin_max:g} V、脚名明确的单向 TVS，用 easyboard parts 核对后补上")
    f.notes.append(f"防反接 {dname} 压降约 0.5–0.85 V；保险丝保持电流 0.5 A（高温下降低，FIO-02）")
    f.net_props = {vin_net: {"kind": "power", "voltageV": vin_max}}
    return f


def t_usb_c_power(spec, vout_net: str = "5V", dp: str = "", dm: str = "", **_):
    """USB-C 设备端：CC1 / CC2 各 5.1 kΩ 下拉（请求默认 5 V）；VBUS 经 SS34 并入 5 V（可与其他 5 V 来源或运算）；
    给出 dp / dm（芯片引脚）时加 USBLC6-2SC6 静电保护，D+ / D− 各接一组 I/O（1、6 / 3、4）。"""
    f = Fragment(spec, "USB-C 输入")
    j = f.part("J", TYPEC)
    rc1 = f.part("R", R0402[5100], "5.1kΩ")
    rc2 = f.part("R", R0402[5100], "5.1kΩ")
    d = f.part("D", SCHOTTKY_3A, "SS34")
    gnd, vbus = _ground(spec), f.unique_net("VBUS")
    f.net(vbus, f"{j}.A4B9", f"{j}.B4A9", f"{d}.2")
    f.net(vout_net, f"{d}.1")
    f.net(gnd, f"{j}.A1B12", f"{j}.B1A12", f"{j}.1", f"{j}.2", f"{j}.3", f"{j}.4", f"{rc1}.2", f"{rc2}.2")
    f.net(f.unique_net("CC1"), f"{j}.A5", f"{rc1}.1")
    f.net(f.unique_net("CC2"), f"{j}.B5", f"{rc2}.1")
    if dp and dm:
        esd = f.part("U", USB_ESD, "USBLC6-2SC6")
        f.net(f.unique_net("USB_DP"), f"{j}.A6", f"{j}.B6", f"{esd}.1", f"{esd}.6", dp)
        f.net(f.unique_net("USB_DN"), f"{j}.A7", f"{j}.B7", f"{esd}.3", f"{esd}.4", dm)
        f.net(vbus, f"{esd}.5")
        f.net(gnd, f"{esd}.2")
    f.net_props = {vout_net: {"kind": "power", "voltageV": 5.0}, vbus: {"kind": "power", "voltageV": 5.0}}
    return f


def t_rs485(spec, ro: str, di: str, de: str, supply: str = "3V3", termination: str = "no", **_):
    """RS-485：SP3485（3.3 V）；RE# 与 DE 接在一起由一个引脚控制收发；VCC 100 nF；A / B 引到 2 位端子；
    终端电阻 120 Ω 可选（总线两端各一只）。"""
    f = Fragment(spec, "RS-485")
    u = f.part("U", RS485, "SP3485EN")
    c = f.part("C", C0402[100e-9], "100nF")
    j = f.part("J", TERMINAL_2P)
    gnd = _ground(spec)
    a, b = f.unique_net("RS485_A"), f.unique_net("RS485_B")
    f.net(f.unique_net("RS485_RO"), f"{u}.1", ro)
    f.net(f.unique_net("RS485_DI"), f"{u}.4", di)
    f.net(f.unique_net("RS485_DE"), f"{u}.2", f"{u}.3", de)
    f.net(a, f"{u}.6", f"{j}.1")
    f.net(b, f"{u}.7", f"{j}.2")
    f.net(supply, f"{u}.8", f"{c}.1")
    f.net(gnd, f"{u}.5", f"{c}.2")
    if termination == "yes":
        # 终端电阻功耗按差分输出上限（≈ 收发器供电电压）算：3.3 V 时 3.3² / 120 ≈ 91 mW，按 50 % 降额要 1206（250 mW）
        from .design.power import voltage_of
        vod = voltage_of(supply, spec.get("netProps") or {}) or 3.3
        t = resistor_for_power(120.0, vod * vod / 120.0)
        rt = f.part("R", t["lcsc"], f"120Ω {t['package']}", todo=t.get("todo"))
        f.net(a, f"{rt}.1")
        f.net(b, f"{rt}.2")
        f.notes.append(f"终端电阻 {t['package']}：发送时两端电压最高约 {vod:g} V，功耗 {vod * vod / 120 * 1000:.0f} mW；"
                       "总线上有 5 V 收发器时按 5 V 再核对（208 mW）[IOT-06、CMP-10]")
    f.notes.append("A / B 走线并行等长；总线两端才接 120 Ω 终端")
    return f


IEC_DI = {1: (15.0, 0.5e-3), 3: (11.0, 1.5e-3)}   # 类型：(ON 下限电压 UH,min，OFF 判定电流 IT,min)；ON 2–15 mA，≤ 5 V 判 0（FIO-04）
R_RATING = {"0402": 0.0625, "0603": 0.1, "0805": 0.125, "1206": 0.25}


def design_di_input(itype: int = 1, supply_v: float = 3.3, rpu: float = 10e3, ctr_min: float = 0.5,
                    vf: tuple = (1.0, 1.4), vf_on: float = 0.8, u_max: float = 30.0, tol: float = 0.01) -> dict:
    """24 V 数字量输入（漏型）：串联电阻 Rs + LED 并联电阻 Rsh，按 IEC 61131-2 四个核对点在最差条件下求解（FIO-04）：
      ① UH,min 时总电流 ≥ 2 mA 且 LED 电流 ≥ 输出侧需要的电流（上拉电流 / 最小 CTR）；② 30 V 时 ≤ 15 mA；
      ③ 5 V 时 LED 两端电压 < 起始导通电压 vf_on（判 0）；④ 电流 ≤ IT,min 时 IT,min·Rsh < vf_on（判 0）。
    最差条件：电阻 ±tol，LED 导通压降 vf 范围，起始导通电压 vf_on（高温更低，取 0.8 V）。Rs 功耗按 30 V、50 % 降额选封装，
    单个电阻不够时拆成两个相同电阻串联。阻值只用常用器件表里有的（基础库优先）。返回 {ok, rs, n, pkg, rsh, checks, …} 或 {ok: False, why}。"""
    from . import library
    if itype not in IEC_DI:
        return {"ok": False, "why": f"Type {itype} 的电流范围（6–30 mA）不适合电阻限流，用限流型输入芯片"}
    uh, it_min = IEC_DI[itype]
    vf_min, vf_max = vf
    if_need = (supply_v - 0.4) / rpu / ctr_min
    vals = {pkg: {p["value"]: p for p in library.find("R", package=pkg)} for pkg in R_RATING}
    rsh_vals = sorted({v for pkg in ("0402", "0603") for v in vals[pkg] if 100 <= v <= 20e3})
    best = None
    for n in (1, 2):
        for pkg in (("0402", "0603", "0805", "1206") if n == 1 else ("0805", "1206")):
            for v, part in vals[pkg].items():
                rs = v * n
                if not 500 <= rs <= 50e3:
                    continue
                p_each = (u_max - vf_min) ** 2 / (rs * (1 - tol)) / n
                if p_each > R_RATING[pkg] * 0.5:
                    continue
                for rsh in rsh_vals:
                    i_on = (uh - vf_max) / (rs * (1 + tol))
                    i_led = i_on - vf_max / (rsh * (1 - tol))
                    i_max = (u_max - vf_min) / (rs * (1 - tol))
                    v_off = 5.0 * rsh * (1 + tol) / (rs * (1 - tol) + rsh * (1 + tol))
                    v_it = it_min * rsh * (1 + tol)
                    if i_on < 2e-3 or i_led < if_need or i_max > 15e-3 or v_off >= vf_on or v_it >= vf_on:
                        continue
                    margin = min(i_on / 2e-3 - 1, i_led / if_need - 1, 15e-3 / i_max - 1, (vf_on - v_off) / vf_on, (vf_on - v_it) / vf_on)
                    key = (n, -round(margin, 4), not part.get("basic"), rs, rsh)
                    if best is None or key < best[0]:
                        best = (key, {"ok": True, "type": itype, "rs": v, "n": n, "pkg": pkg, "rsLcsc": part["lcsc"], "rsh": rsh,
                                      "ifNeed": if_need, "pEach": p_each, "margin": margin,
                                      "checks": {"iOnMa": i_on * 1e3, "iLedOnMa": i_led * 1e3, "iMaxMa": i_max * 1e3,
                                                 "vLedAt5V": v_off, "vLedAtItMin": v_it, "uhMin": uh, "itMinMa": it_min * 1e3}})
        if best:
            break
    if not best:
        return {"ok": False, "why": f"电阻限流在 Type {itype}、30 V 下找不到同时满足四个核对点与功耗降额的阻值组合，用限流型输入芯片或稳压管门限"}
    return best[1]


def t_opto_input(spec, pin: str, supply: str = "3V3", supply_v: float = 3.3, type: int = 1, vin: float = 24.0, **_):
    """光耦隔离的 24 V 数字量输入（EL357N，漏型），按 IEC 61131-2 Type 1（默认，触点与三线传感器）或 Type 3 设计：
    输入侧串联电阻 Rs、LED 并联电阻 Rsh 抬高门限（≤ 5 V 与小漏电流时判 0），阻值由 design_di_input 在最差条件下求解；
    反并联 1N4148W 防接反；输出侧集电极 10 kΩ 上拉到 supply 后接芯片引脚（输入有电时引脚为低）。输入两端引到端子。"""
    f = Fragment(spec, "隔离输入")
    d = design_di_input(int(type), float(supply_v))
    j = f.part("J", TERMINAL_2P)
    u = f.part("U", OPTO, "EL357N")
    dp = f.part("D", SIGNAL_DIODE, "1N4148W")
    rpu = f.part("R", R0402[10000], "10kΩ")
    an, cat, raw = f.unique_net("IN_P"), f.unique_net("IN_N"), f.unique_net("IN_RAW")
    f.net(raw, f"{j}.1")
    if d["ok"]:
        chain = [f.part("R", d["rsLcsc"], f"{_fmt(d['rs'], 'Ω')} {d['pkg']}") for _ in range(d["n"])]
        nodes = [raw] + [f.unique_net("IN_MID") for _ in range(d["n"] - 1)] + [an]
        for k, r in enumerate(chain):
            f.net(nodes[k], f"{r}.1")
            f.net(nodes[k + 1], f"{r}.2")
        sh = resistor(d["rsh"])
        rsh = f.part("R", sh["lcsc"], _fmt(d["rsh"], "Ω"), todo=sh.get("todo"))
        f.net(an, f"{rsh}.1")
        f.net(cat, f"{rsh}.2")
        c = d["checks"]
        f.notes.append(f"IEC 61131-2 Type {d['type']}：Rs = {d['n']} × {_fmt(d['rs'], 'Ω')}（{d['pkg']}，30 V 时每只 {d['pEach'] * 1000:.0f} mW），"
                       f"Rsh = {_fmt(d['rsh'], 'Ω')}；最差条件核对：{c['uhMin']:g} V 时总电流 {c['iOnMa']:.2f} mA（≥ 2）、LED {c['iLedOnMa']:.2f} mA"
                       f"（≥ 需要 {d['ifNeed'] * 1000:.2f}）；30 V 时 {c['iMaxMa']:.1f} mA（≤ 15）；5 V 时 LED 两端 {c['vLedAt5V']:.2f} V、"
                       f"{c['itMinMa']:g} mA 时 {c['vLedAtItMin']:.2f} V（< 0.8 V 判 0）")
        f.notes.append("假设：LED 压降 1.0–1.4 V、起始导通 0.8 V（高温）、光耦最小 CTR 50 %（小电流与老化后）、电阻 ±1 %；按所用光耦手册核对")
    else:
        rs = e24((vin - 1.2) / 5e-3)
        rsel = resistor_for_power(rs, (vin - 1.2) ** 2 / rs)
        r1 = f.part("R", rsel["lcsc"], f"{_fmt(rs, 'Ω')} {rsel['package']}", todo=rsel.get("todo"))
        f.net(raw, f"{r1}.1")
        f.net(an, f"{r1}.2")
        f.todo.append(f"{u}：{d['why']}；当前为单电阻限流，不满足 IEC 61131-2 的 OFF 区要求")
    f.net(an, f"{u}.1", f"{dp}.1")
    f.net(cat, f"{j}.2", f"{u}.2", f"{dp}.2")
    f.net(f.unique_net("IN_OUT"), f"{u}.4", f"{rpu}.1", pin)
    f.net(supply, f"{rpu}.2")
    f.net(_ground(spec), f"{u}.3")
    return f


def t_i2c_sensor(spec, scl: str, sda: str, supply: str = "3V3", pullups: str = "yes", **_):
    """I²C 温湿度传感器 AHT20：VDD 100 nF 去耦；SCL / SDA 4.7 kΩ 上拉（100 kHz；同一总线只需一组上拉）。"""
    f = Fragment(spec, "温湿度传感器")
    u = f.part("U", AHT20, "AHT20")
    c = f.part("C", C0402[100e-9], "100nF")
    gnd = _ground(spec)
    s_cl, s_da = f.unique_net("I2C_SCL"), f.unique_net("I2C_SDA")
    f.net(s_cl, f"{u}.3", scl)
    f.net(s_da, f"{u}.4", sda)
    f.net(supply, f"{u}.2", f"{c}.1")
    f.net(gnd, f"{u}.5", f"{c}.2")
    if pullups == "yes":
        r1 = f.part("R", R0402[4700], "4.7kΩ")
        r2 = f.part("R", R0402[4700], "4.7kΩ")
        f.net(s_cl, f"{r1}.1")
        f.net(s_da, f"{r2}.1")
        f.net(supply, f"{r1}.2", f"{r2}.2")
    return f


def t_relay(spec, pin: str, coil_supply: str = "5V", coil_a: str = "2", coil_b: str = "5", com: str = "1", no: str = "4", nc: str = "3", **_):
    """继电器：SRD-05VDC-SL-C，AO3400A 低边驱动（栅极 100 Ω、10 kΩ 下拉），线圈反并 1N4148W 续流；触点 COM / NO 引到端子。
    该器件符号引脚未命名：默认 coil=2,5、com=1、no=4、nc=3 需按手册核对后用参数改正。"""
    f = Fragment(spec, "继电器输出")
    k = f.part("K", RELAY_5V, "SRD-05VDC")
    q = f.part("Q", NMOS)
    rg = f.part("R", R0402[100], "100Ω")
    rpd = f.part("R", R0402[10000], "10kΩ")
    d = f.part("D", SIGNAL_DIODE, "1N4148W")
    j = f.part("J", TERMINAL_2P)
    gnd = _ground(spec)
    drv, gate, low = f.unique_net("RLY_DRV"), f.unique_net("RLY_G"), f.unique_net("RLY_COIL")
    f.net(drv, pin, f"{rg}.1")
    f.net(gate, f"{rg}.2", f"{rpd}.1", f"{q}.1")
    f.net(gnd, f"{rpd}.2", f"{q}.2")
    f.net(low, f"{q}.3", f"{k}.{coil_b}", f"{d}.2")
    f.net(coil_supply, f"{k}.{coil_a}", f"{d}.1")
    f.net(f.unique_net("RLY_COM"), f"{k}.{com}", f"{j}.1")
    f.net(f.unique_net("RLY_NO"), f"{k}.{no}", f"{j}.2")
    f.todo.append(f"{k}：核对 SRD-05VDC-SL-C 引脚定义（当前 coil={coil_a},{coil_b} com={com} no={no} nc={nc}）")
    return f


TEMPLATES.update({"buck": t_buck, "input-protect": t_input_protect, "usb-c-power": t_usb_c_power, "rs485": t_rs485,
                  "opto-input": t_opto_input, "i2c-sensor": t_i2c_sensor, "relay": t_relay})
DOCS.update({"buck": t_buck.__doc__, "input-protect": t_input_protect.__doc__, "usb-c-power": t_usb_c_power.__doc__, "rs485": t_rs485.__doc__,
             "opto-input": t_opto_input.__doc__, "i2c-sensor": t_i2c_sensor.__doc__, "relay": t_relay.__doc__})
