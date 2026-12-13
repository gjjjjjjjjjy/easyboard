"""发版核对：下单前核对编辑器导出的 Gerber、BOM、坐标文件与 IPC-D-356A 网表，并写出下单文件。

文件由 eda/js/pcb_export.js 在编辑器里生成（Gerber 为一键导出的默认设置，BOM 与坐标文件是 UTF-16 的 TAB 分隔 csv，
坐标文件单位 mm、原点在板框左下角）。这里只解析与核对，不改板子；解析函数不依赖编辑器，可用存下来的文件测试。

核对项（条目编号 R01…；级别 error 会让发版核对不通过，warn 为提示，info 为说明）：
  R01 Gerber 必需层（顶 / 底铜、顶 / 底阻焊、顶丝印、板框）齐全且有内容；顶 / 底阻焊为空而该面有贴片件时报错
  R02 文件格式：Gerber 含 %FS、%MO、结尾 M02；钻孔含 M48 与孔位
  R03 钻孔文件缺失（板上有过孔或通孔焊盘时）、板框不闭合、Gerber 板框与 PCB 板框尺寸不符
  R10 BOM 缺规格里的器件（error）、BOM 多出规格里没有的器件（warn）
  R11 BOM 的立创编号与规格不一致，或不是「C + 数字」（空、「<型号>.1」这类，error）
  R12 BOM 数量不等于位号个数、位号重复（error）
  R20 坐标文件与 BOM 的位号不一致（error）
  R21 坐标不在板框内（error）
  R22 坐标文件的层、角度、坐标缺失或不是数字（error）；通孔器件不会被贴片，列出（info）
  R30 扩展库种类统计与同值同封装的基础库替代（info；换料费见 DFM-02，不写金额）
  R40 过孔压焊盘（warn，design/via_check.py）
  R50 IPC-D-356A 网表与规格逐网络比对（error）；没有规格时只做格式检查
  R90 某个文件导出失败（warn）
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from .design.stackup import routing_stack

MM_PER_MIL = 0.0254

GERBER_ROLES = {
    "GTL": "顶层铜", "GBL": "底层铜", "GTS": "顶层阻焊", "GBS": "底层阻焊", "GTO": "顶层丝印", "GBO": "底层丝印",
    "GTP": "顶层锡膏", "GBP": "底层锡膏", "GKO": "板框", "GML": "板框", "DRL": "钻孔",
}
REQUIRED = ("GTL", "GBL", "GTS", "GBS", "GTO", "GKO")   # 缺任何一个都报错
LCSC_RE = re.compile(r"C\d+")


def err(level: str, code: str, message: str) -> dict:
    return {"level": level, "code": code, "message": message}


def decode_text(data: bytes) -> str:
    """编辑器导出的 csv 为 UTF-16（带 BOM）；其他常见编码也兼容。"""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gbk", errors="replace")


# ---------------------------------------------------------------------------- Gerber

def _num(token: str, decimals: int) -> float:
    return int(token) / (10 ** decimals)


def gerber_layers(zip_bytes: bytes) -> list[dict]:
    """Gerber zip 里每个图层 / 钻孔文件：{name, ext, role, size, text}。非 Gerber 文件（下单说明、飞针 json、钻孔示意图）忽略。"""
    out = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        for info in z.infolist():
            ext = info.filename.rsplit(".", 1)[-1].upper() if "." in info.filename else ""
            role = GERBER_ROLES.get(ext) or ("内层铜" if re.fullmatch(r"G\d+", ext) else None)
            if not role or info.file_size == 0 and ext not in GERBER_ROLES:
                continue
            out.append({"name": info.filename, "ext": ext, "role": role, "size": info.file_size,
                        "text": z.read(info).decode("utf-8", errors="replace")})
    return out


def gerber_stats(text: str) -> dict:
    """图层内容统计：绘制 / 闪烁 / 区域填充操作数，格式头与结束标记。"""
    commands = re.sub(r"G04[^*]*\*", "", text)
    draw_ops = len(re.findall(r"D01\*", commands))
    ops = draw_ops + len(re.findall(r"D03\*", commands)) + commands.count("G36*")
    fs = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", text)
    return {"ops": ops, "drawOps": draw_ops, "hasFS": "%FS" in text, "hasMO": "%MO" in text, "hasM02": text.rstrip().endswith("M02*") or "M02*" in text[-40:],
            "decimals": int(fs.group(2)) if fs else None, "inch": "%MOIN*%" in text, "trailingZero": bool(re.search(r"%FSTA", text))}


def outline_extent(text: str) -> dict | None:
    """板框层的坐标范围（mm）与是否闭合。只解析直线段 G01，圆弧只取端点。无法解析时返回 None。"""
    st = gerber_stats(text)
    if st["decimals"] is None or st["trailingZero"]:
        return None
    k = 25.4 if st["inch"] else 1.0
    x = y = None
    pts, paths, cur = [], [], []
    for cmd in re.findall(r"([^*%]+)\*", text):
        m = re.fullmatch(r"(?:G0[123])?(?:X(-?\d+))?(?:Y(-?\d+))?(?:I-?\d+)?(?:J-?\d+)?D0([123])", cmd.strip())
        if not m:
            continue
        if m.group(1) is not None:
            x = _num(m.group(1), st["decimals"]) * k
        if m.group(2) is not None:
            y = _num(m.group(2), st["decimals"]) * k
        if x is None or y is None:
            continue
        if m.group(3) == "2":
            if len(cur) > 1:
                paths.append(cur)
            cur = [(x, y)]
        else:
            cur.append((x, y))
        pts.append((x, y))
    if len(cur) > 1:
        paths.append(cur)
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    closed = bool(paths) and all(abs(p[0][0] - p[-1][0]) < 1e-3 and abs(p[0][1] - p[-1][1]) < 1e-3 for p in paths)
    return {"minX": min(xs), "minY": min(ys), "maxX": max(xs), "maxY": max(ys), "width": max(xs) - min(xs), "height": max(ys) - min(ys),
            "closed": closed}


def drill_stats(text: str) -> dict:
    return {"m48": any(ln.strip() == "M48" for ln in text.splitlines()[:12]),
            "tools": len(re.findall(r"^T\d+C[\d.]+", text, re.M)),
            "holes": len(re.findall(r"^X-?[\d.]+Y-?[\d.]+", text, re.M)),
            "end": text.rstrip().endswith("M30")}


# ---------------------------------------------------------------------------- BOM / 坐标 / IPC

def parse_bom(text: str) -> list[dict]:
    """BOM 行：{no, quantity, comment, refs[], footprint, value, mpn, manufacturer, lcsc, supplier}。"""
    rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
    if not rows:
        return []
    head = [h.strip() for h in rows[0]]
    col = lambda r, name: (r[head.index(name)].strip() if name in head and head.index(name) < len(r) else "")
    out = []
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        refs = [x.strip() for x in col(r, "Designator").replace("，", ",").split(",") if x.strip()]
        q = col(r, "Quantity")
        out.append({"no": col(r, "No."), "quantity": int(q) if q.isdigit() else None, "comment": col(r, "Comment"), "refs": refs,
                    "footprint": col(r, "Footprint"), "value": col(r, "Value"), "mpn": col(r, "Manufacturer Part"),
                    "manufacturer": col(r, "Manufacturer"), "lcsc": col(r, "Supplier Part"), "supplier": col(r, "Supplier")})
    return out


def _mm(text: str) -> float | None:
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(mm|mil)?\s*", text or "")
    if not m:
        return None
    return float(m.group(1)) * (MM_PER_MIL if m.group(2) == "mil" else 1.0)


def parse_cpl(text: str) -> list[dict]:
    """坐标文件行：{ref, footprint, x, y, layer, rotation, smd}（x、y 为 mm，解析失败为 None）。"""
    rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
    if not rows:
        return []
    head = [h.strip() for h in rows[0]]
    col = lambda r, name: (r[head.index(name)].strip() if name in head and head.index(name) < len(r) else "")
    out = []
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        rot = col(r, "Rotation")
        try:
            rotation = float(rot)
        except ValueError:
            rotation = None
        out.append({"ref": col(r, "Designator"), "footprint": col(r, "Footprint"), "x": _mm(col(r, "Mid X")), "y": _mm(col(r, "Mid Y")),
                    "layer": col(r, "Layer"), "rotation": rotation, "smd": col(r, "SMD").lower() == "yes"})
    return out


def parse_ipc(text: str) -> dict:
    """IPC-D-356A：317（通孔）/ 327（贴片）记录按固定列取网络（4–17 列）、位号（21–26 列）、引脚（27 列起，前缀 -）。
    返回 {pins: {"U1.5": 网络}, nets: {网络: [引脚…]}, header: bool}。网络名最长 14 个字符，更长的被截断。"""
    pins: dict[str, str] = {}
    for ln in text.splitlines():
        if ln[:3] not in ("317", "327") or len(ln) < 28:
            continue
        net, ref, pin = ln[3:17].strip(), ln[20:26].strip(), ln[26:31].strip().lstrip("-")
        if ref and pin:
            pins[f"{ref}.{pin}"] = net
    nets: dict[str, list[str]] = {}
    for p, n in pins.items():
        nets.setdefault(n, []).append(p)
    return {"pins": pins, "nets": nets, "header": "IPC-D-356" in text}


# ---------------------------------------------------------------------------- 核对

def _check_gerber(layers: list[dict], expect: dict, items: list[dict]) -> dict:
    by_ext: dict[str, list[dict]] = {}
    for ly in layers:
        by_ext.setdefault(ly["ext"], []).append(ly)
    info = {"files": [{"name": ly["name"], "role": ly["role"], "size": ly["size"]} for ly in layers]}
    missing = [f"{GERBER_ROLES[e]}（.{e}）" for e in REQUIRED if e not in by_ext]
    if missing:
        items.append(err("error", "R01", f"Gerber 缺必需层：{'、'.join(missing)}"))
    inner_files = {ext for ext in by_ext if re.fullmatch(r"G\d+", ext)}
    count = expect["copperLayers"]
    last_inner = len(inner_files) if count is None else count - 2
    inner = tuple(f"G{i}" for i in range(1, last_inner + 1))
    for ext in ("GTL", *inner, "GBL"):
        amount = len(by_ext.get(ext, []))
        if amount > 1 or (ext in inner and amount == 0):
            items.append(err("error", "R01", f"Gerber .{ext} 应有且仅有一份铜层文件"))
    unexpected = sorted(inner_files.difference(inner))
    if unexpected:
        items.append(err("error", "R01", f"Gerber 包含额外内层铜文件：{', '.join(unexpected)}"))
    info["copperLayers"] = [e for e in ("GTL", *inner, "GBL") if e in by_ext]
    ground_inner = expect["groundPlaneFiles"]
    unused_inner = set()
    for e in (*REQUIRED, *inner):
        for ly in by_ext.get(e, []):
            st = gerber_stats(ly["text"])
            if not (st["hasFS"] and st["hasMO"] and st["hasM02"]):
                items.append(err("error", "R02", f"{ly['name']} 格式不完整（缺 {'%FS ' if not st['hasFS'] else ''}{'%MO ' if not st['hasMO'] else ''}{'M02' if not st['hasM02'] else ''}），文件可能被截断"))
            if e in inner:
                # EasyEDA 将走线及铜区轮廓写为 D01，通孔与过孔铜环是 D03 闪烁。
                if not st["drawOps"]:
                    if e in ground_inner:
                        items.append(err("error", "R01", f"{ly['name']} 的内层参考地没有铜皮图形"))
                    else:
                        unused_inner.add(e)
                continue
            if st["ops"]:
                continue
            need = {"GTL": True, "GBL": True, "GKO": True, "GTS": expect["topSmd"], "GBS": expect["bottomParts"], "GTO": expect["parts"] > 0}[e]
            items.append(err("error" if need else "info", "R01", f"{ly['name']}（{ly['role']}）没有任何内容"
                             + ("" if need else "；该面没有器件，属正常")))
    if unused_inner:
        info["innerLayersWithoutTracesOrPours"] = [e for e in inner if e in unused_inner]
        layers = "、".join(info["innerLayersWithoutTracesOrPours"])
        items.append(err("info", "R01", f"内层 {layers} 未走线、未铺铜。按所选板厂工艺核对成品板厚和铜覆盖要求"))
    drills = by_ext.get("DRL", [])
    holes = 0
    for ly in drills:
        ds = drill_stats(ly["text"])
        holes += ds["holes"]
        if not ds["m48"] or not ds["holes"] and ds["tools"]:
            items.append(err("error", "R02", f"{ly['name']} 钻孔文件格式不完整（{'缺 M48 头 ' if not ds['m48'] else ''}{'有刀具没有孔位' if ds['tools'] and not ds['holes'] else ''}）"))
    if not drills and expect["holes"]:
        items.append(err("error", "R03", "没有钻孔文件，但板上有过孔或通孔焊盘"))
    info["drillHoles"] = holes
    for ly in by_ext.get("GKO", []):
        ext = outline_extent(ly["text"])
        if ext is None:
            items.append(err("warn", "R03", f"{ly['name']} 板框无法解析，跳过板框核对"))
            continue
        info["outline"] = ext
        if not ext["closed"]:
            items.append(err("error", "R03", "Gerber 板框不是闭合轮廓：板厂会判为板框缺失"))
        want = expect.get("outlineMm")
        if want and (abs(ext["width"] - want[0]) > 0.1 or abs(ext["height"] - want[1]) > 0.1):
            items.append(err("error", "R03", f"Gerber 板框 {ext['width']:.2f}×{ext['height']:.2f} mm 与 PCB 板框 {want[0]:.2f}×{want[1]:.2f} mm 不符"))
    return info


def _check_bom(rows: list[dict], expect: dict, items: list[dict]) -> dict:
    want = expect.get("parts") or {}                # 位号 → 立创编号（None 表示只知道位号）
    seen: dict[str, str] = {}
    dup = []
    for r in rows:
        if r["quantity"] is not None and r["quantity"] != len(r["refs"]):
            items.append(err("error", "R12", f"BOM 第 {r['no']} 行「{r['comment']}」数量 {r['quantity']} 与位号个数 {len(r['refs'])}（{','.join(r['refs'])}）不符"))
        if r["quantity"] is None:
            items.append(err("error", "R12", f"BOM 第 {r['no']} 行「{r['comment']}」没有数量"))
        if not LCSC_RE.fullmatch(r["lcsc"]):
            items.append(err("error", "R11", f"BOM 第 {r['no']} 行「{r['comment']}」（{','.join(r['refs'])}）的立创编号「{r['lcsc'] or '空'}」不是 C 加数字：下单时不会匹配到立创料"))
        for ref in r["refs"]:
            if ref in seen:
                dup.append(ref)
            seen[ref] = r["lcsc"]
    if dup:
        items.append(err("error", "R12", f"BOM 位号重复：{'、'.join(sorted(set(dup)))}"))
    missing = sorted(set(want) - set(seen))
    if missing:
        items.append(err("error", "R10", f"BOM 缺少规格里的器件：{'、'.join(missing)}"))
    extra = sorted(set(seen) - set(want)) if want else []
    if extra:
        items.append(err("warn", "R10", f"BOM 里有规格中没有的器件：{'、'.join(extra)}"))
    for ref, code in sorted(want.items()):
        if code and ref in seen and seen[ref] and LCSC_RE.fullmatch(seen[ref]) and seen[ref] != code:
            items.append(err("error", "R11", f"{ref} 的立创编号 BOM 里是 {seen[ref]}，规格里是 {code}"))
    return {"rows": len(rows), "parts": len(seen), "refs": sorted(seen)}


def _check_cpl(cpl: list[dict], bom_refs: set[str], extent: dict | None, items: list[dict]) -> dict:
    refs = [c["ref"] for c in cpl]
    only_cpl, only_bom = sorted(set(refs) - bom_refs), sorted(bom_refs - set(refs))
    if only_bom:
        items.append(err("error", "R20", f"坐标文件缺少 BOM 里的器件：{'、'.join(only_bom)}"))
    if only_cpl:
        items.append(err("error", "R20", f"坐标文件里有 BOM 没有的器件：{'、'.join(only_cpl)}"))
    if len(refs) != len(set(refs)):
        items.append(err("error", "R20", "坐标文件里有重复位号"))
    bad = [c["ref"] for c in cpl if c["x"] is None or c["y"] is None or not c["layer"] or c["rotation"] is None]
    if bad:
        items.append(err("error", "R22", f"坐标文件中坐标、层或角度缺失 / 不是数字：{'、'.join(bad)}"))
    odd = [c["ref"] for c in cpl if c["layer"] and c["layer"].upper() not in ("T", "B", "TOP", "BOTTOM")]
    if odd:
        items.append(err("error", "R22", f"坐标文件的层不是 T / B：{'、'.join(odd)}"))
    if extent:
        tol = 0.05
        out = [f"{c['ref']}（{c['x']:g}, {c['y']:g}）" for c in cpl if c["x"] is not None and c["y"] is not None and not (
            extent["minX"] - tol <= c["x"] <= extent["maxX"] + tol and extent["minY"] - tol <= c["y"] <= extent["maxY"] + tol)]
        if out:
            items.append(err("error", "R21", f"坐标不在板框 {extent['width']:.1f}×{extent['height']:.1f} mm 内：{'、'.join(out)}"))
    tht = [c["ref"] for c in cpl if not c["smd"]]
    if tht:
        items.append(err("info", "R22", f"通孔器件不会被贴片，需自己焊接或另选插件服务：{'、'.join(tht)}"))
    return {"rows": len(cpl), "tht": tht}


def _check_ipc(ipc: dict, spec_nets: dict[str, list[str]] | None, items: list[dict]) -> dict:
    """按连通关系比对：规格里同一网络的引脚在 PCB 里必须在同一个网络（否则有连线没连上），不同网络的引脚不能落进同一个 PCB 网络（短路）。
    不比网络名（未命名网络在 PCB 里叫 $1N… 之类）。编辑器导出 IPC 时，长于 4 个字符的焊盘号会被改名（4.1.126 实测：A1B12 → T1），
    这类引脚不参与比对；网络名最长 14 个字符，前 14 个字符相同的网络不做短路判断。"""
    if not ipc["header"] or not ipc["pins"]:
        items.append(err("warn", "R50", "IPC-D-356A 网表没有解析出任何引脚，跳过网表比对"))
        return {"pins": 0}
    if not spec_nets:
        return {"pins": len(ipc["pins"]), "nets": len(ipc["nets"]), "compared": False}
    pin_of = lambda p: p.split(".", 1)[1]
    renamed_refs = {p.split(".")[0] for pins in spec_nets.values() for p in pins if len(pin_of(p)) > 4}
    prefix: dict[str, set[str]] = {}
    for n in spec_nets:
        prefix.setdefault(n[:14], set()).add(n)
    problems = []
    owner = {p: n for n, pins in spec_nets.items() for p in pins}
    for net, pins in sorted(spec_nets.items()):
        known = [p for p in pins if len(pin_of(p)) <= 4]
        absent = [p for p in known if p not in ipc["pins"]]
        if absent:
            problems.append(f"{net}：引脚 {'、'.join(absent)} 在 PCB 网表里不存在")
        got = {ipc["pins"][p] for p in known if p in ipc["pins"]}
        if len(got) > 1:
            problems.append(f"{net} 在 PCB 里被拆成 {len(got)} 个网络（{'、'.join(sorted(got))}）：有连线没连上")
    for net, pins in sorted(ipc["nets"].items()):
        if net in ("N/C", "") or not net.strip():
            continue
        names = {owner[p] for p in pins if p in owner}
        if len(names) > 1 and not any(len(prefix.get(n[:14], ())) > 1 for n in names):
            problems.append(f"PCB 网络 {net} 把规格里的 {'、'.join(sorted(names))} 连在了一起：短路")
        stray = [p for p in pins if p not in owner and not (p.split(".")[0] in renamed_refs and re.fullmatch(r"T\d+", pin_of(p)))]
        if stray and names:
            problems.append(f"PCB 网络 {net} 多接了规格里没有的引脚 {'、'.join(stray)}")
    if problems:
        items.append(err("error", "R50", "PCB 网表与规格不符：" + "；".join(problems[:8]) + ("…" if len(problems) > 8 else "")))
    named = sum(1 for n in ipc["nets"] if n.strip() and n != "N/C")   # N/C 是编辑器给未接引脚的统称，不是规格里的网络
    return {"pins": len(ipc["pins"]), "nets": len(ipc["nets"]), "namedNets": named, "compared": True, "problems": problems}


def _classify(lcsc: str, part_class: dict, table: dict) -> str:
    """basic / preferred / extended / unknown。优先用编辑器解析的 JLCPCB Part Class，其次用常用器件表。"""
    cls = (part_class.get(lcsc) or "").lower()
    if cls.startswith("basic"):
        return "basic"
    if "preferred" in cls:
        return "preferred"
    if "extended" in cls:
        return "extended"
    row = table.get(lcsc)
    if row is not None:
        return "basic" if row.get("basic") else "extended"
    return "unknown"


def _infer(row: dict, bom: dict) -> dict | None:
    """常用器件表里没有的器件，从 BOM 的位号前缀、值与封装名推断同值同封装的筛选条件。"""
    from . import library
    kind = {"R": "R", "C": "C", "L": "L"}.get(bom["refs"][0][:1].upper()) if bom["refs"] else None
    value = library.parse_value(bom["value"])
    pkg = re.search(r"(0201|0402|0603|0805|1206|1210)", bom["footprint"])
    if not (kind and value and pkg):
        return None
    return {"kind": kind, "value": value, "package": pkg.group(1)}


def extended_report(rows: list[dict], part_class: dict | None = None) -> dict:
    """扩展库种类统计，并为扩展库的阻容感给出同值同封装的基础库替代。换料费按种类收（DFM-02），不写金额。"""
    from . import library
    table = {p["lcsc"]: p for p in library.parts()}
    part_class = part_class or {}
    kinds: dict[str, dict] = {}
    for r in rows:
        if not r["lcsc"]:
            continue
        k = kinds.setdefault(r["lcsc"], {"lcsc": r["lcsc"], "refs": [], "mpn": r["mpn"], "value": r["value"], "footprint": r["footprint"], "bom": r})
        k["refs"] += r["refs"]
    out = {"basic": [], "preferred": [], "extended": [], "unknown": []}
    suggestions = []
    for code, k in kinds.items():
        cls = _classify(code, part_class, table)
        out[cls].append({"lcsc": code, "refs": k["refs"], "mpn": k["mpn"]})
        if cls != "extended":
            continue
        cur = table.get(code)
        want = ({"kind": cur["kind"], "value": cur.get("value"), "package": cur.get("package")} if cur and cur.get("value") is not None else _infer(k, k["bom"]))
        if not want or want["kind"] not in ("R", "C", "L") or want.get("value") is None:
            continue
        need_v = cur.get("voltage") if cur else None
        diel = next((d for d in ("C0G", "NP0", "X7R", "X5R", "Y5V") if cur and d in cur.get("spec", "").upper()), None)
        cands = [c for c in library.find(want["kind"], want["value"], want["package"], min_v=need_v, basic_only=True)
                 if not diel or diel in c.get("spec", "").upper()]
        if cands:
            c = cands[0]
            caveat = "" if cur else "（原件不在常用器件表，耐压 / 介质 / 功率需自己核对）"
            suggestions.append({"from": code, "refs": k["refs"], "to": c["lcsc"], "toMpn": c["mpn"], "toSpec": c.get("spec", ""),
                                "fromSpec": cur.get("spec", "") if cur else "", "caveat": caveat})
    return {**out, "suggestions": suggestions}


def _check_ground_straps(spec, pcb, items):
    """Measure the declared straight pad-to-via copper using the native release readback."""
    from .design.direct_route import verify_kept
    from .design.ground import VIA_DIA, CLEAR
    from .design.netclass import reference_ground
    net = reference_ground(spec)
    metrics = {}
    for key, width in spec.routing.get("groundInputStraps", {}).items():
        if pcb is None or any(k not in pcb for k in ("pads","lines","vias")):
            items.append(err("error","R01",f"{key} 静态接地输入缺少焊盘、铜线或孔的实际回读"))
            continue
        ref, number = key.split(".")
        lands = [p for p in pcb["pads"].get(ref,{}).get("pads",[]) if str(p["num"]) == number and p["net"] == net and p.get("layer") == 1]
        if len(lands) != 1:
            items.append(err("error","R01",f"{key} 没有读回唯一的顶层主地焊盘"))
            continue
        p = lands[0]
        a = (p["x"],p["y"])
        ends = []
        lines = [l for l in pcb["lines"] if l["net"] == net and l["layer"] == 1 and abs(l["width"]-width) <= .01]
        for v in pcb["vias"]:
            if v["net"] != net:
                continue
            b = (v["x"],v["y"])
            dx,dy = abs(a[0]-b[0]),abs(a[1]-b[1])
            if min(dx,dy) > .11:
                continue
            length = max(dx,dy)
            edge = p["w"]/2 if dx>dy else p["h"]/2
            if length <= edge or length > edge+CLEAR+VIA_DIA/2+40.11:
                continue
            track = {"net":net,"layer":1,"from":key,"to":"地过孔","points":[a,b]}
            if verify_kept([track],lines,tol=.11)["kept"] == 1:
                ends.append((length,b))
        if ends:
            length, via = min(ends)
            metrics[key] = {"net":net,"widthMil":width,"lengthMil":round(length,2),"viaMil":list(via)}
        else:
            items.append(err("error","R01",f"{key} 未读到从焊盘连续走至邻近同网孔的 {width:g} mil 顶层铜线"))
    return metrics


def _check_top_routes(spec, pcb, items):
    nets = [net for net, props in spec.net_props.items() if props.get("topOnly")]
    metrics = {}
    if not nets:
        return metrics
    if pcb is None or any(key not in pcb for key in ("pads", "lines", "arcs", "vias")):
        items.append(err("error", "R01", "顶层网络需要回读实际焊盘、铜线、弧线和过孔"))
        return metrics
    pin_nets = {f"{ref}.{p['num']}": p["net"] for ref, part in pcb["pads"].items() for p in part["pads"]}
    for net in nets:
        names = {pin_nets.get(pin) for pin in spec.nets[net]}
        if len(names) != 1 or not all(names):
            items.append(err("error", "R01", f"{net} 的规格焊盘未映射到同一个 PCB 网络"))
            continue
        actual = names.pop()
        layers = sorted({obj["layer"] for key in ("lines", "arcs") for obj in pcb[key] if obj["net"] == actual})
        vias = sum(v["net"] == actual for v in pcb["vias"])
        metrics[net] = {"pcbNet": actual, "layers": layers, "vias": vias}
        if layers != [1] or vias:
            items.append(err("error", "R01", f"{net} 指定顶层，实际走线层 {layers}，过孔 {vias} 个"))
    return metrics


def check(files: dict[str, bytes], spec=None, pcb: dict | None = None, part_class: dict | None = None,
          failed: dict[str, str] | None = None) -> dict:
    """核对一组导出文件。files：gerber（zip）、bom、cpl、ipc 的原始字节（缺的不给）；failed：导出失败的文件及原因。
    spec：DesignSpec（可选，给了才能核对立创编号与网络）；pcb：pcb_pads.js 的返回（可选，用于板框尺寸、过孔压焊盘、有无孔）；
    part_class：立创编号 → JLCPCB Part Class（可选）。返回 {items, ok, stats, extended}。"""
    items: list[dict] = []
    stats: dict = {}
    for key, why in (failed or {}).items():
        items.append(err("warn", "R90", f"{ {'gerber': 'Gerber', 'bom': 'BOM', 'cpl': '坐标文件', 'ipc': 'IPC 网表'}.get(key, key) } 导出失败：{why}"))
    want_parts: dict[str, str | None] = {}
    if spec is not None:
        want_parts = {p.ref: p.lcsc for p in spec.parts}
        straps = _check_ground_straps(spec, pcb, items)
        if straps:
            stats["groundInputStraps"] = straps
        top_routes = _check_top_routes(spec, pcb, items)
        if top_routes:
            stats["topRoutes"] = top_routes
    elif pcb:
        want_parts = {ref: None for ref in pcb.get("pads", {})}
    bom = parse_bom(decode_text(files["bom"])) if "bom" in files else []
    cpl = parse_cpl(decode_text(files["cpl"])) if "cpl" in files else []
    if "bom" in files and not bom:
        items.append(err("error", "R10", "BOM 是空的"))
    outline = None
    if pcb and pcb.get("outline"):
        b = pcb["outline"]
        outline = ((b[2] - b[0]) * MM_PER_MIL, (b[3] - b[1]) * MM_PER_MIL)
    top_smd = any(c["smd"] and c["layer"].upper() in ("T", "TOP") for c in cpl) if cpl else bool(want_parts)
    bottom = any(c["layer"].upper() in ("B", "BOTTOM") for c in cpl)
    has_holes = bool(pcb and (pcb.get("vias") or any(q.get("tht") for c in pcb.get("pads", {}).values() for q in c["pads"]))) if pcb else True
    expect = {"topSmd": top_smd, "bottomParts": bottom, "parts": len(want_parts) or len(cpl), "holes": has_holes, "outlineMm": outline}
    actual = len(pcb["copper"]) if pcb and "copper" in pcb else None
    count = spec.copper_layers if spec is not None else actual
    if spec is not None and actual is not None and actual != count:
        items.append(err("error", "R01", f"PCB 有 {actual} 个铜层，规格要求 {count} 层"))
    expect["copperLayers"] = count
    expect["groundPlaneFiles"] = set()
    if spec is not None and count > 2:
        stack = routing_stack(count)
        expect["groundPlaneFiles"] = {f"G{stack['copper'].index(layer)}" for layer in stack["groundPlanes"]}
    if count is not None and count > 2 and "gerber" not in files:
        items.append(err("error", "R01", f"{count} 层板缺少 Gerber 压缩包，无法核对内层铜"))
    extent = None
    if "gerber" in files:
        try:
            g = _check_gerber(gerber_layers(files["gerber"]), expect, items)
            with zipfile.ZipFile(io.BytesIO(files["gerber"])) as z:   # 压缩包里另有钻孔图、飞针文件、下单说明等，不计入图层
                g["zipEntries"] = len(z.infolist())
            stats["gerber"] = g
            extent = g.get("outline")
        except zipfile.BadZipFile:
            items.append(err("error", "R01", "Gerber 文件不是有效的 zip"))
    if bom:
        stats["bom"] = _check_bom(bom, {"parts": want_parts}, items)
    if cpl:
        stats["cpl"] = _check_cpl(cpl, set(stats.get("bom", {}).get("refs", [r for b in bom for r in b["refs"]])) if bom else {c["ref"] for c in cpl}, extent, items)
    if "ipc" in files:
        stats["ipc"] = _check_ipc(parse_ipc(decode_text(files["ipc"])), spec.nets if spec is not None else None, items)
    ext = {}
    if bom:
        ext = extended_report(bom, part_class)
        n_ext, n_all = len(ext["extended"]), len(ext["basic"]) + len(ext["preferred"]) + len(ext["extended"]) + len(ext["unknown"])
        msg = (f"BOM {n_all} 种料：基础库 {len(ext['basic'])}、扩展库 {n_ext}"
               + (f"、优选扩展库 {len(ext['preferred'])}" if ext["preferred"] else "") + (f"、未能判定 {len(ext['unknown'])}" if ext["unknown"] else "")
               + "。扩展库每种另收一次换料费，与用量无关（金额以下单页为准）[DFM-02]")
        items.append(err("info", "R30", msg))
        if ext["extended"]:
            items.append(err("info", "R30", "扩展库：" + "；".join(f"{x['lcsc']}（{','.join(x['refs'])}）" for x in ext["extended"])))
        for s in ext["suggestions"]:
            items.append(err("info", "R30", f"{s['from']}（{','.join(s['refs'])}）可换成基础库 {s['to']} {s['toMpn']}"
                             f"{'（' + s['toSpec'] + '）' if s['toSpec'] else ''}：同值同封装，省一种换料费{s['caveat']}"))
    if pcb and pcb.get("pads"):
        from .design.via_check import lint_items, via_in_pad
        v = via_in_pad(pcb["pads"], pcb.get("vias", []))
        stats["viaInPad"] = {"vias": v["vias"], "overlaps": len(v["overlaps"]), "thermal": len(v["thermal"])}
        items += lint_items(v, "R40")
    return {"items": items, "ok": not any(i["level"] == "error" for i in items), "stats": stats, "extended": ext}


def provenance(run_dir: Path, report: dict, pcb_uuid: str, board: str, spec_sha: str | None) -> tuple[dict, list[dict]]:
    """下单文件出自哪一次运行、哪一版规格。build 末尾的发版核对就是本次运行；单独的 release 命令在同一运行记录目录里
    找最近一次改过这块板（pcbUuid 相同；旧记录没有 ids 时按工程名 + 板名匹配 modify）的 build / modify 运行，
    比对规格指纹（DesignSpec.fingerprint）。返回 (记录, 核对项)。"""
    info = {"board": board, "pcbUuid": pcb_uuid, "specSha256": spec_sha, "buildRun": None, "buildOk": None,
            "buildSpecSha256": None, "specMatchesBuild": None}
    items: list[dict] = []
    found = None
    if (report.get("ids") or {}).get("pcbUuid") == pcb_uuid:
        found = report
        info.update(buildRun=str(run_dir), buildOk=True)
    else:
        for d in sorted((x for x in run_dir.parent.iterdir() if x.is_dir() and x != run_dir), key=lambda x: x.name, reverse=True):
            try:
                r = json.loads((d / "report.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            # A modify run that stopped before entering the editor cannot be the source of manufacturing copper.
            history = r.get("steps", [])
            if (r.get("targetMode")=="modify" and history and
                    all(step["name"] in {"lint","environment","claim_session","find_board"} for step in history)):
                continue
            if r.get("stage") == "schematic":
                continue
            if r.get("stage") in ("layout", "route"):
                writes = {"pcb_import", "pcb_clear", "pcb_apply", "pcb_repour", "pcb_reroute"}
                if not any(step["name"] in writes for step in history):
                    continue
            ids = r.get("ids") or {}
            if ids.get("pcbUuid") == pcb_uuid or (not ids and r.get("targetMode") == "modify" and r.get("board") == board
                                                   and r.get("project") == report.get("project")):
                found = r
                complete = r.get("stage") != "layout" and r.get("routeRequested") is not False
                info.update(buildRun=str(d), buildOk=bool(r.get("ok")) and complete)
                break
    if found is None:
        items.append(err("warn", "R91", f"运行记录目录 {run_dir.parent} 里找不到改过板子「{board}」的 build / modify 记录，"
                                        "无法确认下单文件出自哪一版规格；用构建时的 --runs 目录重跑 release"))
        return info, items
    info["buildSpecSha256"] = found.get("specSha256")
    run_name = Path(info["buildRun"]).name
    if not info["buildOk"]:
        items.append(err("warn", "R93", f"最近一次改这块板的运行 {run_name} 没有完成（{found.get('error') or '未通过'}），"
                                        "板子可能停在中间状态；修好后重跑，再导出下单文件"))
    if spec_sha is None:
        items.append(err("info", "R92", f"未给 --spec：这块板最近一次由 {run_name} 生成（规格指纹 {info['buildSpecSha256'] or '未记录'}），"
                                        "无法确认与手上的规格一致"))
    elif not info["buildSpecSha256"]:
        items.append(err("warn", "R92", f"{run_name} 早于规格指纹记录，无法确认给定规格就是生成这块板的那一版"))
    else:
        info["specMatchesBuild"] = info["buildSpecSha256"] == spec_sha
        if not info["specMatchesBuild"]:
            items.append(err("error", "R92", f"给定规格（指纹 {spec_sha}）与最近一次生成这块板的 {run_name}（指纹 {info['buildSpecSha256']}）不同："
                                             "下单文件不是这份规格的产物；先用这份规格原位重跑（--target modify），再导出"))
    return info, items


def summarize(res: dict) -> str:
    e = sum(i["level"] == "error" for i in res["items"])
    w = sum(i["level"] == "warn" for i in res["items"])
    s = res["stats"]
    parts = []
    if "gerber" in s:
        o = s["gerber"].get("outline")
        n, total = len(s["gerber"]["files"]), s["gerber"].get("zipEntries")
        parts.append(f"Gerber 图层与钻孔 {n} 个文件" + (f"（压缩包共 {total} 项）" if total and total > n else "")
                     + (f"，板框 {o['width']:.1f}×{o['height']:.1f} mm" if o else ""))
        if s["gerber"].get("innerLayersWithoutTracesOrPours"):
            layers = "、".join(s["gerber"]["innerLayersWithoutTracesOrPours"])
            parts.append(f"内层 {layers} 未走线、未铺铜")
    if "bom" in s:
        parts.append(f"BOM {s['bom']['rows']} 行 / {s['bom']['parts']} 个器件")
    if "cpl" in s:
        parts.append(f"坐标 {s['cpl']['rows']} 个")
    if "ipc" in s and s["ipc"].get("compared"):
        n = s["ipc"].get("namedNets", s["ipc"]["nets"])
        parts.append(f"网表 {n} 个网络" + ("与规格一致" if not s["ipc"].get("problems") else "与规格不符")
                     + ("（另有未接引脚 N/C）" if n < s["ipc"]["nets"] else ""))
    x = res.get("extended") or {}
    if x:
        parts.append(f"扩展库 {len(x['extended'])} 种" + (f"（{len(x['suggestions'])} 种可换基础库）" if x["suggestions"] else ""))
    head = ("✓ 通过" if res["ok"] else f"✗ {e} 个错误") + (f"，{w} 个提示" if w else "")
    bad = "".join(f"；{i['code']} {i['message']}" for i in res["items"] if i["level"] in ("error", "warn"))
    return head + "：" + "，".join(parts) + bad


# ---------------------------------------------------------------------------- 写文件

def write_files(out: Path, name: str, files: dict[str, bytes]) -> list[str]:
    """下单文件写到 out。BOM 与坐标文件保留编辑器原始字节，另存一份 UTF-8 便于阅读。
    坐标文件在编辑器里没有扩展名，保存时加 .csv（内容不变）。"""
    out.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r'[\\/:*?"<>|\s]+', "_", name) or "board"
    written = []

    def put(fname: str, data: bytes) -> None:
        (out / fname).write_bytes(data)
        written.append(fname)

    if "gerber" in files:
        put(f"{safe}_gerber.zip", files["gerber"])
    for key, label in (("bom", "BOM"), ("cpl", "CPL")):
        if key in files:
            put(f"{safe}_{label}.csv", files[key])
            put(f"{safe}_{label}.utf8.csv", decode_text(files[key]).replace("\r\n", "\n").encode("utf-8"))
    if "ipc" in files:
        put(f"{safe}.356a", files["ipc"])
    return written


def render_md(name: str, res: dict, written: list[str]) -> str:
    lines = [f"# 发版核对：{name}", "", ("结果：通过" if res["ok"] else "结果：不通过（有错误）"), "",
             "| 级别 | 编号 | 内容 |", "| --- | --- | --- |"]
    order = {"error": 0, "warn": 1, "info": 2}
    for i in sorted(res["items"], key=lambda i: (order[i["level"]], i["code"])):
        lines.append(f"| {i['level']} | {i['code']} | {i['message'].replace('|', '/')} |")
    pv = res.get("provenance") or {}
    if pv.get("buildRun"):
        lines += ["", f"来源：板子 {pv['board']}（PCB {pv['pcbUuid']}）由运行 `{Path(pv['buildRun']).name}` 生成，"
                      f"规格指纹 {pv.get('buildSpecSha256') or '未记录'}"
                      + ("，与给定规格一致" if pv.get("specMatchesBuild") else "，与给定规格不同" if pv.get("specMatchesBuild") is False else "")]
    if "physicalStackup" in res.get("stats",{}):
        f=res["stats"]["physicalStackup"]
        labels={True:"所列层厚相符",False:"编辑器与订板目标有差异",None:"缺少可比较的编辑器数据"}
        lines.extend(["","## 板厂叠层与工程回读","",f"订板选择 **{f['reference']}**，标称 {f['nominalMm']:g} mm。{labels[f['matches']]}。",
                      "","| 物理层（从顶到底） | 订板目标 mm | 编辑器回读 mm |","| --- | ---: | ---: |"])
        for row in f["rows"]:
            value="未核实" if row["editorMm"] is None else f"{row['editorMm']:g}"
            lines.append(f"| {row['layer']} | {row['targetMm']:g} | {value} |")
        lines.extend(["","随 Gerber 向板厂注明这份叠层和目标阻抗，并核对订单设置。表格记录工程几何；实物阻抗需用测试条或样板测量。"])
    if written:
        lines += ["", "下单文件（同目录）：", ""] + [f"- {w}" for w in written]
    lines += ["", "说明：Gerber 与钻孔来自编辑器一键导出的默认设置；BOM 与坐标文件的原始文件是 UTF-16，`.utf8.csv` 为同内容的 UTF-8 副本。"
              "换料费、贴片类型见 hardware/manufacturing.md 的 DFM-02，盘中孔见 DFM-03，坐标与旋转角见 DFM-05。"]
    return "\n".join(lines) + "\n"
