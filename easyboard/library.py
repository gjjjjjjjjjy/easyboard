"""常用器件表：已在嘉立创 EDA 器件库核对过的通用器件（电阻、电容、二极管、MOS、晶振、连接器等），基础库优先。

数据在 data/common_parts.json，由编辑器的器件库接口查得（编号、型号、封装、基础 / 扩展库、立创参数摘要），
不是凭记忆写的；核对日期写在文件里。模板与 Agent 选被动器件时先查这里，查不到再用 `easyboard parts` 核对新料号。
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).with_name("data") / "common_parts.json"
PKG_ORDER = ["0201", "0402", "0603", "0805", "1206", "1210", "1812", "2010", "2512"]
KINDS = {
    "R": "电阻", "C": "电容", "LED": "发光二极管", "D": "二极管", "ZD": "稳压管", "TVS": "TVS", "ESD": "静电保护",
    "NMOS": "N 沟道 MOS", "PMOS": "P 沟道 MOS", "NPN": "NPN 三极管", "PNP": "PNP 三极管", "XTAL": "晶振",
    "FB": "磁珠", "L": "电感", "F": "保险丝", "J": "连接器", "SW": "按键", "OPAMP": "运放", "CMP": "比较器",
    "REF": "基准", "IF": "接口芯片", "MEM": "存储", "BAT": "电池管理", "OPTO": "光耦", "NTC": "热敏电阻", "BUZ": "蜂鸣器",
    "REG": "稳压器", "LOGIC": "逻辑", "MOV": "压敏电阻", "SENSOR": "传感器", "RELAY": "继电器",
}
UNIT = {"R": "Ω", "C": "F", "L": "H", "XTAL": "Hz", "FB": "Ω", "ZD": "V", "F": "A"}
SI = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}


def parse_value(text) -> float | None:
    """「4.7kΩ」「4k7」「100nF」「8MHz」「32.768kHz」「0Ω」→ 数值；认不出返回 None。"""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)
    s = str(text).strip().replace("Ω", "").replace("ohm", "").replace("Hz", "").replace("F", "").replace("H", "").strip()
    m = re.fullmatch(r"(\d+)([pnuµμmkKMG])(\d+)", s)            # 4k7、2u2
    if m:
        return float(f"{m[1]}.{m[3]}") * SI[m[2]]
    m = re.fullmatch(r"(\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*([pnuµμmkKMG]?)", s)
    if not m:
        return None
    return float(m[1]) * SI.get(m[2], 1.0)


def fmt(v: float | None, unit: str = "") -> str:
    if v is None:
        return ""
    if v == 0:
        return f"0{unit}"
    for k, s in ((1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p")):
        if abs(v) >= k * 0.9999:
            return f"{v / k:.4g}{s}{unit}"
    return f"{v:g}{unit}"


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def parts() -> list[dict]:
    return load()["parts"]


def _same(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and (a == b or abs(a - b) <= 1e-6 * max(abs(a), abs(b)))


def _pkg_rank(p: dict) -> int:
    return PKG_ORDER.index(p["package"]) if p.get("package") in PKG_ORDER else len(PKG_ORDER)


def find(kind: str | None = None, value=None, package: str | None = None, text: str | None = None,
         min_v: float | None = None, basic_only: bool = False) -> list[dict]:
    """按类别、数值、封装、关键字（型号或参数摘要里出现）、最低耐压筛选；基础库在前，再按封装从小到大。"""
    v = parse_value(value) if value is not None else None
    out = []
    for p in parts():
        if kind and p["kind"] != kind.upper():
            continue
        if v is not None and not _same(p.get("value"), v):
            continue
        if package and p.get("package") != package:
            continue
        if text and text.lower() not in f"{p['mpn']} {p.get('spec', '')} {p.get('note', '')}".lower():
            continue
        if min_v is not None and (p.get("voltage") is None or p["voltage"] < min_v):
            continue
        if basic_only and not p.get("basic"):
            continue
        out.append(p)
    return sorted(out, key=lambda p: (not p.get("basic"), _pkg_rank(p), p.get("voltage") or 0, p.get("value") or 0, p["mpn"]))


SMALL = ("0402", "0603")


def resistor(ohm: float, package: str | None = None) -> dict | None:
    """指定封装时只在该封装里找；不指定时依次取 0402 基础库、0603 基础库、0402 扩展库、0603 扩展库
    （基础库免换料费；0603 基础库的阻值比 0402 多得多）。"""
    got = find("R", ohm, package)
    if package:
        return got[0] if got else None
    for basic in (True, False):
        for pkg in SMALL:
            hit = [p for p in got if p["package"] == pkg and bool(p.get("basic")) == basic]
            if hit:
                return hit[0]
    return None


def capacitor(farad: float, package: str | None = None, min_v: float | None = None, dielectric: str | None = None) -> dict | None:
    """同值电容里取：满足耐压与介质要求，基础库优先，封装尽量小。dielectric 如 C0G、X7R、X5R。"""
    got = [p for p in find("C", farad, package, min_v=min_v) if not dielectric or dielectric.upper() in p.get("spec", "").upper()]
    return got[0] if got else None


def nearest(kind: str, target: float, package: str | None = None, dielectric: str | None = None) -> dict | None:
    """表里与目标值最接近的器件（对数距离），用于负载电容这类「取最近标准值」的场合。"""
    import math
    cands = [p for p in find(kind, package=package) if p.get("value") and (not dielectric or dielectric.upper() in p.get("spec", "").upper())]
    if not cands:
        return None
    best = min(abs(math.log(p["value"] / target)) for p in cands)
    return next(p for p in cands if abs(abs(math.log(p["value"] / target)) - best) < 1e-9)


def row(p: dict) -> str:
    cls = "基础库" if p.get("basic") else "扩展库"
    val = fmt(p.get("value"), UNIT.get(p["kind"], "")) if p.get("value") is not None else ""
    extra = f"  {p['note']}" if p.get("note") else ""
    return f"{p['lcsc']:<10} {p['kind']:<5} {val:<9} {p.get('package', ''):<14} {cls}  {p['mpn']}  {p.get('spec', '')}{extra}".rstrip()


def summary() -> list[str]:
    d = load()
    counts: dict[str, list[int]] = {}
    for p in d["parts"]:
        c = counts.setdefault(p["kind"], [0, 0])
        c[0] += 1
        c[1] += bool(p.get("basic"))
    lines = [f"常用器件表：{len(d['parts'])} 个，核对日期 {d['verified']}（{d['source']}）"]
    for k, (n, b) in sorted(counts.items(), key=lambda x: list(KINDS).index(x[0]) if x[0] in KINDS else 99):
        lines.append(f"  {k:<5} {KINDS.get(k, k):<10} {n:>4} 个（基础库 {b}）")
    lines.append("查询：easyboard common R 4.7k [--package 0603]；common C 10u --min-v 16；common TVS；common --text SS34")
    return lines
