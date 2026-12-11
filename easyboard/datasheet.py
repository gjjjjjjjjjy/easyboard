"""读数据手册（Agent 自带）：按立创编号下载手册 PDF，在本地解析出引脚表（编号、名称、类型、功能），
与编辑器符号、规格的 pinNames 比对。只在本地解析，不上传任何云端服务。

手册地址取自立创商品页的 pdfUrl；下载后缓存在用户缓存目录（macOS / Linux：~/.cache/easyboard/datasheets，Linux 尊重 XDG_CACHE_HOME；
Windows：%LOCALAPPDATA%\\easyboard\\datasheets），解析结果另存为 <编号>.pins.json。

引脚表识别（启发式，结果附「与符号一致率」供判断可信度）：
  1 逐页找表格：表头含 pin / 引脚 / 管脚 / name / 名称 / function / 功能 / 封装名等；竖排表头在文字层里是倒序的，正反都试。
  2 编号列：大多数单元格是引脚号（数字或 A1、B12 这类）；有多个封装列时按料号或封装表头选列，封装未定位时报告待核。
  3 名称列：表头含 name / 名称 / symbol / 符号，否则取大多数是字母数字名称的一列；类型列：type / I/O / 类型；功能列：function / description / 功能 / 说明。
  4 表格认不出时退到按行匹配文字：「编号 名称 说明」。
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (easyboard datasheet fetcher)"}
STOP_NAMES = {"PIN", "PINS", "NOTE", "NOTES", "TABLE", "FIGURE", "FIG", "PAGE", "TOP", "VIEW", "FRONT", "BOTTOM", "SIDE", "PACKAGE"}
RELIABLE = 0.6   # 识别出的引脚占期望引脚的比例达到此值才算可信
MAX_PAGES = 80


def cache_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform.startswith("linux") and os.environ.get("XDG_CACHE_HOME"):
        base = Path(os.environ["XDG_CACHE_HOME"]).expanduser()
    else:
        base = Path.home() / ".cache"
    d = base / "easyboard" / "datasheets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def pdf_url(lcsc: str) -> str | None:
    req = urllib.request.Request(f"https://www.lcsc.com/product-detail/{lcsc}.html", headers=UA)
    html = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "replace")
    m = re.search(r'pdfUrl["\\]*\s*:\s*["\\]*"?(https?:[^"\\]+(?:\\/[^"\\]+)*)', html)
    return m.group(1).replace("\\u002F", "/").replace("\\/", "/") if m else None


def fetch(lcsc: str) -> Path:
    """下载（或取缓存的）手册 PDF。"""
    path = cache_dir() / f"{lcsc}.pdf"
    if path.exists() and path.read_bytes()[:4] == b"%PDF":
        return path
    url = pdf_url(lcsc)
    if not url:
        raise RuntimeError(f"{lcsc} 的商品页没有手册地址")
    data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120).read()
    if data[:4] != b"%PDF":
        raise RuntimeError(f"{lcsc} 下载到的不是 PDF：{url}")
    path.write_bytes(data)
    return path


def _clean(s) -> str:
    s = (s or "").replace("\n", " ")
    s = re.sub(r"\(\d\)", "", s)
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\bV (\w)", r"V\1", s)
    return s.strip()


PIN_NO = re.compile(r"^(?:\d{1,3}|[A-T]\d{1,2}|[AB]\d{1,2}[AB]\d{1,2}|EP|PAD|TAB)$", re.I)
NAME = re.compile(r"^(?=[A-Z0-9_#+/.-]{1,25}$)\d*[A-Z][A-Z0-9_#+/.-]*$", re.I)
H_NUM = re.compile(r"(pin\s*(no|number|#)?|引脚号|管脚号|脚号|序号|编号|^no\.?$|number|位置|^pin$)", re.I)
H_NAME = re.compile(r"(name|名称|symbol|符号|引脚名|管脚名)", re.I)
H_TYPE = re.compile(r"(\btype\b|类型|^i/?o$|方向)", re.I)
ELECTRICAL = re.compile(r"\b(min|typ|max|unit|parameter|conditions?)\b|最小|典型|最大|单位|测试条件", re.I)
H_FUNC = re.compile(r"(function|description|功能|说明|描述|alternate|default|remap)", re.I)


def pin_numbers(cell: str) -> list[str]:
    """「5」→[5]；「1, 2, 11」→[1, 2, 11]；「36-53」「36~53」→ 36..53；「A4B9」原样。"""
    out = []
    for part in re.split(r"[,，、;；\s]+", cell or ""):
        m = re.fullmatch(r"(\d{1,3})\s*[-~～–]\s*(\d{1,3})", part)
        if m and int(m.group(1)) < int(m.group(2)) <= 300:
            out += [str(k) for k in range(int(m.group(1)), int(m.group(2)) + 1)]
        elif PIN_NO.match(part):
            out.append(part.upper())
    return out


def _is_pin_cell(v: str) -> bool:
    return bool(v) and bool(pin_numbers(v)) and all(PIN_NO.match(x) for x in pin_numbers(v))


def _col_score(values: list[str], pat) -> float:
    vals = [v for v in values if v]
    return sum(1 for v in vals if pat.match(v)) / max(1, len(vals))


def _tables(pdf_path: Path):
    import pdfplumber
    with pdfplumber.open(str(pdf_path)) as pdf:
        for pn, page in enumerate(pdf.pages[:MAX_PAGES], 1):
            try:
                tabs = page.extract_tables()
            except Exception:  # noqa: BLE001 —— 个别页面版面异常时跳过
                continue
            for t in tabs:
                if t and len(t) >= 3:
                    yield pn, [[_clean(c) for c in row] for row in t]


class PackageColumnError(ValueError):
    """有多个封装的编号列，当前器件未能定位到对应列。"""


def _header_rows(rows: list[list[str]]) -> list[list[str]]:
    head_n = 1
    for k in range(min(3, len(rows))):  # 表头可能占 1–3 行：直到出现编号样的数据行
        if sum(1 for v in rows[k] if _is_pin_cell(v)) / max(1, len(rows[k])) >= 0.2 and k > 0:  # 数据行（如「GND | 1,2,11 | P | 接地」）
            break
        head_n = k + 1
    return rows[:head_n]


def _from_table(rows: list[list[str]], package: str | None, expect: int | None, part: str | None = None) -> dict | None:
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    head_n = len(_header_rows(rows))
    head = [" ".join(rows[k][i] for k in range(head_n)).strip() for i in range(width)]
    head_rev = [h[::-1] for h in head]
    if ELECTRICAL.search(" ".join(head)):  # 电气参数表（Min / Typ / Max / Unit）不是引脚表
        return None
    body = rows[head_n:]
    cols = list(zip(*body)) if body else []
    if not cols:
        return None
    filled = lambda col: [v for v in col if v and v not in ("-", "—", "–", "NC", "/")]  # 「-」表示该封装没有这个引脚，不计入
    num_cols = [i for i in range(width) if filled(cols[i]) and sum(1 for v in filled(cols[i]) if _is_pin_cell(v)) / len(filled(cols[i])) >= 0.6]
    if not num_cols:
        return None
    package_cols = [i for i in num_cols if re.search(r"(?:SOT|SOIC|SSOP|SOP|QFP|QFN|BGA|DIP|DFN|WLCSP)[- ]?\d+", head[i]+" "+head_rev[i], re.I)]
    for hint in (part, re.split(r"[-/]", part, maxsplit=1)[0] if part else None, package):  # 料号优先（同一张表里列出多个型号时，如 CH340G / CH340C），其次封装名
        if not hint:
            continue
        pk = re.sub(r"[^A-Z0-9]", "", hint.upper())
        hit = [i for i in num_cols if pk and (pk in re.sub(r"[^A-Z0-9]", "", head[i].upper()) or pk in re.sub(r"[^A-Z0-9]", "", head_rev[i].upper()))]
        if hit:
            num_cols = hit
            break
    else:
        if len(package_cols) > 1:
            raise PackageColumnError(f"手册含多个封装编号列，需核对型号 {part}、封装 {package}：{[head[i].strip() for i in package_cols]}")
    named = [i for i in num_cols if H_NUM.search(head[i]) or H_NUM.search(head_rev[i])]
    if expect:  # 覆盖 1..N 最好的编号列
        def cover(i):
            got = {x for v in cols[i] for x in pin_numbers(v)}
            return len(got & {str(k) for k in range(1, expect + 1)})
        num_col = max(num_cols, key=lambda i: (cover(i), i in named))
    else:
        num_col = (named or num_cols)[0]
    name_col = next((i for i in range(width) if i != num_col and (H_NAME.search(head[i]) or H_NAME.search(head_rev[i]))
                     and _col_score(list(cols[i]), NAME) >= 0.5), None)
    if name_col is None:
        cands = [i for i in range(width) if i not in num_cols
                 and not (H_TYPE.search(head[i]) or H_TYPE.search(head_rev[i]))
                 and _col_score(list(cols[i]), NAME) >= 0.6]
        name_col = cands[0] if cands else None
    if name_col is None:
        return None
    type_col = next((i for i in range(width) if i not in (num_col, name_col) and (H_TYPE.search(head[i]) or H_TYPE.search(head_rev[i]))), None)
    func_cols = [i for i in range(width) if i not in (num_col, name_col, type_col) and i not in num_cols
                 and (H_FUNC.search(head[i]) or H_FUNC.search(head_rev[i]))]
    out = {"__head__": " ".join(head)}
    matrix = bool(re.search(r"\bSymbol\b", " ".join(head), re.I) and re.search(r"Pin Numbers", " ".join(head), re.I))
    prev_num = ""
    for r in body:
        cell = r[num_col]
        if cell:
            prev_num = cell
        name = r[name_col]
        description = " ".join(r[i] for i in func_cols)
        qualifier = re.match(r"^([A-Z]+[0-9]{2,})([A-Z])((?:/[A-Z])+|)\s*[:：]", description)
        if qualifier:
            family, first, others = qualifier.groups()
            variants = {family+suffix for suffix in [first, *others.split("/")[1:]]}
            if part is None:
                raise PackageColumnError(f"引脚功能随完整型号变化，见 {sorted(variants)}")
            if part.upper() not in variants:
                continue
            cell = prev_num

        if not name or not NAME.match(name.split(" ")[0]):
            continue
        for no in pin_numbers(cell):
            if matrix and no in out:
                previous_names = out[no]["name"].split("/")
                if name not in previous_names:
                    out[no]["name"] = "/".join([*previous_names, name])
                continue
            out[no] = {"name": name, "type": r[type_col] if type_col is not None else "",
                       "function": " / ".join(r[i] for i in func_cols if r[i])[:200]}
    return out if len(out) > 1 else None


def _from_text(pdf_path: Path, expect: int | None) -> dict:
    """表格认不出时：在含「pin / 引脚」字样的页里按行匹配「编号 名称 说明」。"""
    import pdfplumber
    best: dict = {}
    with pdfplumber.open(str(pdf_path)) as pdf:
        for pn, page in enumerate(pdf.pages[:MAX_PAGES], 1):
            text = page.extract_text() or ""
            if not re.search(r"pin|引脚|管脚", text, re.I):
                continue
            got = _pins_from_lines(text, expect, pn)
            if len(got) > len(best):
                best = got
    return best


def _pins_from_lines(text: str, expect: int | None, pn: int) -> dict:
    """逐行认「Pin 1 - RO - 说明」与「1 RO 说明」。有的 PDF 字体把数字映射成控制字符（如「1」读成 \\x18），
    这种编号读不出的行按上一行编号 + 1 记，只在紧接着的下一行编号正好再 + 1 时才采用，免得把乱码行认错。"""
    got, last, pending = {}, 0, None
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r"^Pin\s*(\d{1,3}|[\x00-\x1f�]{1,3})?\s*[-–:]\s*([A-Z][A-Za-z0-9_#+/]{0,20})\s*[-–:]\s*(.*)$", line, re.I)
        if m:
            raw = m.group(1) or ""
            no = int(raw) if raw.isdigit() else last + 1
            row = {"name": m.group(2), "type": "", "function": m.group(3)[:200], "page": pn}
            ok = (not expect or no <= expect) and m.group(2).upper() not in STOP_NAMES
            if raw and not raw.isdigit():
                pending = (no, row) if ok else None   # 编号乱码：等下一行确认
            else:
                if pending and raw and int(raw) == pending[0] + 1:
                    got.setdefault(str(pending[0]), pending[1])
                pending = None
                if ok:
                    got.setdefault(str(no), row)
            last = no
            continue
        m = re.match(r"^(\d{1,3})\s+([A-Z][A-Z0-9_#+\-/]{0,20})\s*(.*)$", line)
        if m and (not expect or int(m.group(1)) <= expect) and m.group(2).upper() not in STOP_NAMES:
            got.setdefault(m.group(1), {"name": m.group(2), "type": "", "function": m.group(3)[:200], "page": pn})
    return got


def extract_pins(pdf_path: Path, package: str | None = None, expect: int | None = None, part: str | None = None,
                 expected_pins: set | None = None) -> dict:
    """返回 {pins: {编号: {name, type, function, page}}, method}。
    每张候选表按「与期望引脚编号的重合数 − 名称不像引脚名的行数」打分，取最高的一张，再并入其他页上同宽度、
    补充新引脚且不冲突的续表。期望引脚编号来自编辑器符号（只用来挑表，不用来定名称）。"""
    want = {str(x).upper() for x in (expected_pins or [])} or ({str(k) for k in range(1, expect + 1)} if expect else set())
    cands, unresolved = [], []
    previous = None
    for pn, rows in _tables(pdf_path):
        # 续页首行只含前一页的说明尾句。按说明列的位置识别，有些原厂表在其右侧另有备注列。
        if previous is not None and pn == previous[0] + 1 and len(rows[0]) == len(previous[1][0]):
            headers = previous[1]
            description_cols = {i for row in headers for i, cell in enumerate(row) if H_FUNC.search(cell)}
            occupied = {i for i, cell in enumerate(rows[0]) if cell}
            number_cols = {i for i, cell in enumerate(headers[0]) if H_NUM.search(cell) and not H_NAME.search(cell)}
            if occupied and occupied <= description_cols and any(_is_pin_cell(rows[1][i]) for i in number_cols):
                rows = [*headers, *rows[1:]]
        previous = (pn, _header_rows(rows)) if any(H_NAME.search(cell) for cell in rows[0]) else None
        try:
            t = _from_table(rows, package, expect, part)
        except PackageColumnError as exc:
            unresolved.append(f"第 {pn} 页：{exc}")
            continue
        if not t:
            continue
        head = t.pop("__head__", "")
        hit = len(set(t) & want) if want else len(t)
        bad = sum(1 for v in t.values() if not NAME.match(v["name"].split(" ")[0]) or len(v["name"]) < 2)
        cands.append((hit - bad, pn, len(rows[0]), t, head))
    if not cands:
        if unresolved:
            return {"pins": {}, "method": "package-unresolved", "issues": unresolved}
        return {"pins": _from_text(pdf_path, expect), "method": "text"}
    cands.sort(key=lambda c: (-c[0], c[1]))
    score, page, width, best, bhead = cands[0]
    pins = {k: {**v, "page": page} for k, v in best.items()}
    for sc, pn, w, t, head in cands[1:]:
        new = {k: v for k, v in t.items() if k not in pins and (not want or k in want)}
        # 续表：同宽度、表头相同（或续页没有表头）、相距不超过 8 页、与已有引脚不冲突
        same_head = _norm(head) == _norm(bhead) or not H_NAME.search(head)
        if w == width and abs(pn-page) == 1 and head == bhead and re.search(r"\bSymbol\b", head, re.I) and "Pin Numbers" in head:
            for number, item in t.items():
                if number in pins:
                    aliases = list(dict.fromkeys(pins[number]["name"].split("/") + item["name"].split("/")))
                    pins[number]["name"] = "/".join(aliases)
                else:
                    pins[number] = {**item, "page": pn}
            continue
        if w == width and same_head and new and abs(pn - page) <= 8 and all(pins[k]["name"] == v["name"] for k, v in t.items() if k in pins):
            pins.update({k: {**v, "page": pn} for k, v in new.items()})
    if want and len(set(pins) & want) < len(want) * 0.6:
        txt = _from_text(pdf_path, expect)
        if len(set(txt) & want) > len(set(pins) & want):
            return {"pins": txt, "method": "text"}
    return {"pins": pins, "method": "table"}


def _norm(s: str) -> str:
    return re.sub(r"[\s_\-#\.()]", "", str(s)).upper()


def compare(ds_pins: dict, symbol_pins: dict) -> dict:
    """同编号符号与手册比对，保留 USB 正负极性、低有效状态和 I/O 通道号。"""
    from .verify.pins import symbol_matches_datasheet
    same, diff, missing = 0, [], []
    for no, sname in symbol_pins.items():
        d = ds_pins.get(str(no).upper())
        if not d:
            missing.append(no)
            continue
        if symbol_matches_datasheet(sname, d["name"], d.get("function","")):
            same += 1
        else:
            diff.append({"pin": no, "datasheet": d["name"], "symbol": sname})
    return {"checked": len(symbol_pins), "same": same, "diff": diff, "missing": missing,
            "rate": round(same / max(1, len(symbol_pins)), 3)}


def read(lcsc: str, package: str | None = None, expect: int | None = None, symbol_pins: dict | None = None,
         part: str | None = None) -> dict:
    """下载、解析、比对，并缓存结果到 <编号>.pins.json。part：料号（如 CH340C），用于在多型号表里选列。"""
    pdf = fetch(lcsc)
    res = extract_pins(pdf, package, expect, part, set(symbol_pins) if symbol_pins else None)
    want = set(symbol_pins or {}) or ({str(k) for k in range(1, expect + 1)} if expect else set())
    res["coverage"] = round(len(set(res["pins"]) & {w.upper() for w in want}) / len(want), 3) if want else None
    # 识别出的引脚太少：手册里多半没有引脚表（只画在封装图里），结果不可信，交给人工核对
    res["reliable"] = res["coverage"] is None or res["coverage"] >= RELIABLE
    res.update({"lcsc": lcsc, "pdf": str(pdf), "package": package})
    if symbol_pins:
        res["symbol"] = compare(res["pins"], symbol_pins)
    (cache_dir() / f"{lcsc}.pins.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


def package_hint(footprint: str | None) -> str | None:
    """立创封装名 → 表头里的封装写法：「LQFP-48(7x7)」→ LQFP48，「SOP-16」→ SOP16，「SOT-23-5」→ SOT235。"""
    if not footprint:
        return None
    # 立创 SOT-25-5 的末尾 5 表示脚数；Diodes 等的手册列标题为 SOT25。
    if re.match(r"^SOT[-_ ]?25[-_]5(?:$|[^0-9])", footprint, re.I):
        return "SOT25"
    m = re.match(r"([A-Za-z]+)[-_ ]?(\d+)(?:[-_](\d+))?", footprint)
    return (m.group(1) + m.group(2) + (m.group(3) or "")).upper() if m else None


def brief(res: dict, limit: int = 60) -> list[str]:
    """紧凑输出：每脚一行（编号 名称 类型 功能前 40 字），末行为与符号的一致率。"""
    key = lambda k: (len(k), k)
    lines = list(res.get("issues", []))
    for k in sorted(res["pins"], key=key)[:limit]:
        v = res["pins"][k]
        lines.append(f"{k:>4} {v['name']:<16} {v.get('type', ''):<6} {(v.get('function') or '')[:40]}")
    if not res.get("reliable", True):
        lines.append(f"手册里没有可识别的引脚表（识别 {len(res['pins'])} 脚，覆盖 {res.get('coverage', 0):.0%}），可能只画在封装图里；请对照手册人工核对")
        return lines
    sc = res.get("symbol")
    if sc:
        lines.append(f"与编辑器符号一致 {sc['same']}/{sc['checked']}" + (f"，不一致 {[(d['pin'], d['datasheet'], d['symbol']) for d in sc['diff']]}" if sc["diff"] else "")
                     + (f"，手册里没找到 {sc['missing']}" if sc["missing"] else ""))
    return lines
