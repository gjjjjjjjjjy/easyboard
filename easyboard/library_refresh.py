"""重新生成常用器件表 data/common_parts.json（开发用，需要嘉立创 EDA 客户端在半离线模式运行）。

用法：python -m easyboard.library_refresh [--out easyboard/data/common_parts.json]
  1 电阻：厚声 0402 / 0603（E24）与 0805 / 1206（E12）全系列型号逐个搜索，记录编号与基础 / 扩展库；
  2 电容：三星 CL 系列与风华 CG / B 系列按型号规则搜索，收录 0402–1210 的 C0G / X7R / X5R；
  3 其余类别：PICK 中精选的编号按编号回读核对（型号、封装、库别、参数），再取编辑器符号的引脚号与名称。
同样的器件库数据得到同样的表；基础库归属会随嘉立创调整，定期重跑并在提交说明里写明。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path

from .library import DATA, parse_value

E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
RES_SERIES = {"0402": ("0402WGF{}TCE", E24), "0603": ("0603WAF{}T5E", E24), "0805": ("0805W8F{}T5E", E12), "1206": ("1206W4F{}T5E", E12)}

# 精选的非阻容器件（编号由编辑器回读核对；同型号基础库优先）
PICK = {
 "LED": "C2286 C2290 C12624 C2288 C2287 C2289 C72043 C2297 C34499 C84256 C84259",
 "D": "C81598 C2128 C2480 C13444 C8678 C22452 C306853 C8598 C55544509 C232844 C37704 C266597 C2931736 C95872 C64898 C466495 C5384",
 "ZD": "C2891770 C8056 C8060 C213116 C21563 C8062 C8065 C8066 C2913772 C727006",
 "TVS": "C143135 C356741 C143126 C384895 C357965 C356757 C357961 C356754 C143157 C356769 C266337 C2925506 C2925492",
 "ESD": "C7519 C384887 C85708 C2827694 C383211 C293966",
 "MOV": "C273581",
 "NMOS": "C20917 C14385 C2841377 C8545 C52895 C2944312 C2830320",
 "PMOS": "C10487 C3036708 C2940629 C347476 C16072",
 "NPN": "C20526 C2146 C2150 C8512 C2145 C475630 C2148",
 "PNP": "C8542 C2931711 C2931720",
 "XTAL": "C12674 C115962 C9002 C13738 C16212 C9006 C32346",
 "FB": "C1002 C1015 C1017 C85834",
 "L": "C2903010 C5352103 C6502459 C52164340",
 "F": "C210357 C438897 C89657 C2836286 C20800 C369159 C49318358 C70069 C135346 C46970786",
 "J": "C492401 C49257 C2691448 C492405 C492407 C41355730 C131337 C566011 C158012 C2316 C157991 C474881 C474882 C474892 C474920 C8269 C8270 C165948 C2988369 C2936178 C10418 C5296739",
 "SW": "C318884 C139797 C221880 C2685896 C455280",
 "OPAMP": "C7950 C71035 C7426 C7972 C12399 C2923376 C52941405",
 "CMP": "C7955 C2999981",
 "REF": "C2887585",
 "REG": "C5446 C82942 C51118 C47773 C6186 C2848334 C78988 C191884 C116592 C9864",
 "IF": "C8963 C12084 C38695 C84681 C2977777 C6568 C428937 C3212290 C54858139",
 "MEM": "C6482 C179173 C179171",
 "BAT": "C16581 C32574 C351410",
 "OPTO": "C29981 C109227 C66405",
 "NTC": "C77131 C51597",
 "LOGIC": "C5947 C3754708",
}

# 模板用到、但不在上面类别里或搜索不到的器件（按编号回读）
EXTRA = {"C": "C15850 C18791", "SENSOR": "C2757850", "RELAY": "C35449"}
DROP = re.compile(r"^(二极管配置|数量|灯头类型|晶振类型|安装方式|安装类型|排数|颜色|电路结构|按钮形状|圆针/方针|行距|带支架|开关颜色|透镜颜色|发光角度"
                  r"|工作温度|载带方式|色温|发光强度|触头镀层|耐温|精度|开关长度|开关宽度|开关高度|作用力|工作寿命|参考系列|每排PIN数|公母|端口数量)")


def _values(series, hi=10e6):
    out, d = [], 1.0
    while d <= hi:
        out += [round(v * d, 6) for v in series if v * d <= hi]
        d *= 10
    return out


def _cap_code(pf: float) -> str:
    e, m = 0, pf
    while m >= 100:
        m, e = m / 10, e + 1
    return f"{round(m):02d}{e}"


def cap_keys() -> list[str]:
    e12 = [10, 12, 15, 18, 20, 22, 27, 33, 39, 47, 56, 68, 82]
    keys = [f"{pkg}CG{v}R0C500NT" for v in range(1, 10) for pkg in ("0402", "0603")]      # 1–9 pF C0G
    for v in [x * d for d in (1, 10, 100) for x in e12] + [1000]:
        c = _cap_code(v)
        keys += [f"CL05C{c}JB5NNNC", f"CL10C{c}JB8NNNC", f"0402CG{c}J500NT", f"0603CG{c}J500NT"]
    for v in [x * d for d in (100, 1000, 10000) for x in e12] + [100000]:
        c = _cap_code(v)
        keys += [f"CL05B{c}KB5NNNC", f"CL05B{c}KO5NNNC", f"CL10B{c}KB8NNNC", f"CL10B{c}KO8NNNC", f"0402B{c}K500NT", f"0402B{c}K160NT", f"0603B{c}K500NT"]
    keys += """CL05A224KA5NNNC CL05A474KQ5NNNC CL05A105KA5NQNC CL05A105KQ5NNNC CL05A225MQ5NSNC CL05A475MP5NRNC CL05A106MQ5NUNC
CL10A105KB8NNNC CL10A105KA8NNNC CL10A225KO8NNNC CL10A475KO8NNNC CL10A106KP8NNNC CL10A106MQ8NNNC CL10A226MQ8NRNC CL10B224KB8NNNC CL10B474KA8NNNC
CL21B104KBCNNNC CL21B105KBFNNNE CL21A225KAFNNNE CL21A475KAQNNNE CL21A106KAYNNNE CL21A106KOQNNNE CL21A226MAQNNNE CL21A226MQQNNNE CL21A476MQYNNNE CL21B225KAFNNNE
CL31A106KBHNNNE CL31A226KAHNNNE CL31A476MPHNNNE CL31A107MQHNNNE CL31B105KBHNNNE CL31B225KBHNNNE CL32A106KBJNNNE CL32A226KAJNNNE""".split()
    return list(dict.fromkeys(keys))


def _kv(desc: str) -> dict:
    return dict(x.split(":", 1) for x in (desc or "").split(";") if ":" in x)


def _volts(t):
    m = re.search(r"(\d+(?:\.\d+)?)\s*V", t or "")
    return float(m[1]) if m else None


def _num(d: str, key: str):
    m = re.search(re.escape(key) + r"[^:]*:([\d.]+\s*[pnuµmkKMG]?)(V|A|Hz|H|Ω)", d or "")
    return parse_value(m[1]) if m else None


def _spec(d: str, kind: str) -> str:
    if kind == "J":
        # 接口的插合尺寸和公母属于功能参数，保留完整供应商字段。
        return "；".join(f"{k} {v}" for k, v in _kv(d).items() if v.strip() not in ("", "-") and "�" not in v)
    items = [x for x in (d or "").split(";") if ":" in x and not DROP.match(x) and not x.endswith(":-") and "�" not in x]
    return "；".join(x.replace(":", " ") for x in items)[:90]


def _search(s, keys: list[str], limit: int) -> dict:
    out = {}
    for i in range(0, len(keys), 40):
        got = s.invoke("find_parts", {"queries": [{"key": k, "limit": limit} for k in keys[i:i + 40]]}, 900000)
        errs = got.pop("__errors__", None) or {}
        if errs:                                  # 搜索失败不能当成「没有这个型号」：整表刷新会漏料
            raise RuntimeError(f"器件搜索失败 {len(errs)} 个：" + "；".join(f"{k} {v}" for k, v in list(errs.items())[:5]))
        out.update(got)
    return out


def resolve_picks(s, picks: list[tuple[str, str]]) -> list[dict]:
    """按编号回读核对（型号、封装、库别、参数）并取符号引脚；picks 为 [(类别, 编号)]。"""
    out: list[dict] = []
    codes = [c for _, c in picks]
    info = s.invoke("resolve_parts", {"lcsc": codes}, 900000)
    geo = {}
    for i in range(0, len(codes), 40):
        geo.update(s.invoke("symbol_geometry", {"lcsc": codes[i:i + 40]}, 900000))
    key = lambda k: (len(k), k)
    for kind, c in picks:
        v = info.get(c) or {}
        if not v or "error" in v or not v.get("manufacturerPart"):
            print(f"跳过 {c}：器件库查不到")
            continue
        d = v.get("description") or ""
        e = {"kind": kind, "lcsc": c, "mpn": v["manufacturerPart"], "package": v.get("footprint"), "basic": "Basic" in str(v.get("partClass")), "spec": _spec(d, kind)}
        val = {"ZD": _num(d, "稳压值(标称值)"), "XTAL": _num(d, "频率"), "L": _num(d, "电感值"), "F": _num(d, "保持电流"), "FB": _num(d, "阻抗@频率"),
               "C": parse_value(_kv(d).get("容值"))}.get(kind)
        if val is not None:
            e["value"] = float(f"{val:.6g}")
        vr = {"D": _num(d, "直流反向耐压"), "TVS": _num(d, "反向截止电压") or _num(d, "反向工作电压"), "ESD": _num(d, "反向截止电压") or _num(d, "反向工作电压"),
              "NMOS": _num(d, "漏源电压"), "PMOS": _num(d, "漏源电压"), "NPN": _num(d, "集射极击穿电压"), "PNP": _num(d, "集射极击穿电压"),
              "F": _num(d, "耐压"), "C": _volts(_kv(d).get("额定电压"))}.get(kind)
        if vr is not None:
            e["voltage"] = vr
        pins = {str(p["pinNumber"]): p["pinName"] for p in (geo.get(c) or {}).get("pins", [])}
        if pins:
            e["pins"] = {k: pins[k] for k in sorted(pins, key=key)}
            if len(pins) <= 8 and any(e["pins"][k] and e["pins"][k] != k for k in e["pins"]):
                e["note"] = "引脚 " + " ".join(f"{k}={n}" for k, n in e["pins"].items())
            elif kind == "RELAY":
                e["note"] = "符号引脚未命名：线圈、COM、NO、NC 按手册核对"
        out.append(e)
    return out


def collect(s) -> list[dict]:
    from .circuits import uniroyal_code
    out: list[dict] = []
    plan = [(pkg, v, pat.format(uniroyal_code(v))) for pkg, (pat, series) in RES_SERIES.items() for v in [0.0] + _values(series, 10e6 if pkg in ("0402", "0603") else 10e6)]
    found = _search(s, [m for _, _, m in plan], 3)
    for pkg, v, mpn in plan:
        h = next((x for x in found.get(mpn, []) if x.get("mpn") == mpn), None)
        if h:
            d = _kv(h["desc"])
            out.append({"kind": "R", "value": v, "package": pkg, "lcsc": h["lcsc"], "mpn": mpn, "basic": "Basic" in str(h["cls"]),
                        "spec": " ".join(x for x in (d.get("精度"), d.get("功率"), d.get("工作电压") and "最高 " + d["工作电压"]) if x)})
    seen = set()
    for key, hits in _search(s, cap_keys(), 3).items():
        for h in hits:
            if h.get("mpn") != key or h["lcsc"] in seen or h.get("footprint") not in ("0402", "0603", "0805", "1206", "1210"):
                continue
            d = _kv(h["desc"])
            val = parse_value(d.get("容值") or h.get("value"))
            if val is None:
                continue
            val = float(f"{val:.6g}")
            seen.add(h["lcsc"])
            diel = (d.get("温度系数") or d.get("材质(温度系数)") or "").replace("；", "/")
            out.append({"kind": "C", "value": val, "package": h["footprint"], "lcsc": h["lcsc"], "mpn": h["mpn"], "basic": "Basic" in str(h["cls"]),
                        "voltage": _volts(d.get("额定电压") or h.get("voltage")), "spec": " ".join(x for x in (diel, d.get("精度"), d.get("额定电压")) if x)})
    picks = [(k, c) for k, codes in list(PICK.items()) + list(EXTRA.items()) for c in codes.split() if c not in seen]
    out += resolve_picks(s, picks)
    order = {"R": 0, "C": 1}
    out.sort(key=lambda p: (order.get(p["kind"], 2), p["kind"], p.get("value") or 0, p.get("package") or "", p["mpn"]))
    return out


def write(parts: list[dict], path: Path) -> None:
    head = {"verified": date.today().isoformat(), "source": "嘉立创 EDA 专业版器件库（lib_Device.search / getByLcscIds，半离线在线查询）",
            "note": "basic=true 为嘉立创贴片基础库；spec 为立创参数摘要；pins 为编辑器符号的引脚号与名称（写规格时仍以数据手册为准）"}
    body = ",\n".join(json.dumps(p, ensure_ascii=False) for p in parts)
    path.write_text(json.dumps(head, ensure_ascii=False)[:-1] + ', "parts": [\n' + body + "\n]}\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    from .eda.cli import EdaCli
    ap = argparse.ArgumentParser(prog="python -m easyboard.library_refresh")
    ap.add_argument("--out", default=str(DATA))
    ap.add_argument("--add", nargs="+", metavar="类别:编号", help="只增补几个器件并入现有表（如 TVS:C123456），不重扫全表；同时把它们写进 PICK 再提交")
    a = ap.parse_args(argv)
    with EdaCli.find(None).session() as s:
        if a.add:
            old = json.loads(Path(a.out).read_text(encoding="utf-8"))["parts"]
            have = {p["lcsc"] for p in old}
            new = resolve_picks(s, [tuple(x.split(":", 1)) for x in a.add if x.split(":", 1)[1] not in have])
            parts = old + new
            order = {"R": 0, "C": 1}
            parts.sort(key=lambda p: (order.get(p["kind"], 2), p["kind"], p.get("value") or 0, p.get("package") or "", p["mpn"]))
        else:
            parts = collect(s)
    write(parts, Path(a.out))
    print(f"{len(parts)} 个器件（基础库 {sum(p['basic'] for p in parts)}）→ {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
