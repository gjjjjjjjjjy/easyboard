"""只读核对原生 .epro2/.epcb2 的铺铜对象与已保存的面填充记录。层号为 EDA ID。"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from zipfile import ZipFile


def read_board(path, pcb, kinds, *, footprints=None):
    path = Path(path)
    if path.suffix.lower() == ".epro2":
        with ZipFile(path) as archive:
            source, = [p for p in archive.namelist() if p.endswith(".epru")]
            data = archive.read(source)
    elif path.suffix.lower() == ".epcb2":
        data = path.read_bytes()
    else:
        raise ValueError("需要嘉立创 .epro2 或 .epcb2")
    documents = {}
    active = None
    decoder = json.JSONDecoder()
    for number, line in enumerate(data.decode("utf-8-sig").split("\n"), 1):
        line = line.strip()
        if not line:
            continue
        # 先读完整 JSON 头。删除记录只有分隔符，网名也可能含竖线。
        record, end = decoder.raw_decode(line)
        if line[end:end+2] != "|" * 2:
            raise ValueError(f"原生工程第 {number} 行缺少记录分隔符")
        body = line[end+2:].removesuffix("|")
        kind = record["type"]
        if kind == "DOCHEAD":
            doc = json.loads(body)
            active = None
            if doc["docType"] == "PCB":
                active = documents.setdefault(doc["uuid"], {k: {} for k in kinds})
            elif doc["docType"] == "FOOTPRINT" and footprints is not None:
                active = footprints.setdefault(doc["uuid"], {"PAD": {}, "CANVAS": {}})
        elif active is not None and kind in active:
            key = record["id"]
            if kind == "POURED":
                _, key = json.loads(key)
            if body:
                active[kind][key] = json.loads(body)
            else:
                active[kind].pop(key, None)
    if pcb is None:
        if len(documents) != 1:
            raise ValueError(f"请指定 PCB UUID，当前工程有 {list(documents)}")
        pcb, = documents
    return pcb, documents[pcb]


def board_records(path, pcb, kinds):
    return read_board(path, pcb, kinds)[1]


POUR_TYPES = ("POUR", "POURED", "LAYER", "LAYER_FILL")


def inventory(path, pcb=None):
    return fill_counts(board_records(path, pcb, POUR_TYPES))


def fill_counts(current):
    result = defaultdict(Counter)
    for key, item in current["POUR"].items():
        net, layer = item["netName"], item["layerId"]
        filled = key in current["POURED"] and any(
            piece["fill"] and piece["path"] for piece in current["POURED"][key]["pourFill"])
        result[net, layer]["objects"] += 1
        if filled:
            result[net, layer]["filled"] += 1
    planes = {p["layerId"] for p in current["LAYER"].values() if p["use"] and p["layerType"] == "PLANE"}
    for entry in current["LAYER_FILL"].values():
        for piece in entry["fill"]:
            layer = piece["layerId"]
            if layer in planes and piece["path"]:
                result[piece["netName"], layer]["plane"] += 1
    return result


def supply_notes(board, counts, extra):
    """按源文件分组提示复查对象，不从线宽或铺铜数量推断载流能力。"""
    pads = Counter(item["padNet"] for item in board["PAD_NET"].values())
    nets = {json.loads(key)[1] for key, item in board["NET"].items() if item.get("netType") == "PWR"}
    widths = defaultdict(list)
    for kind in ("LINE", "ARC"):
        for item in board[kind].values():
            if item["netName"]:
                widths[item["netName"]].append(item["width"])
    filled = defaultdict(list)
    for (net, layer), count in counts.items():
        if count["filled"] or count["plane"]:
            filled[net].append(str(layer))
    for name in extra:
        if name not in pads and name not in widths and name not in filled:
            raise ValueError(f"结果板缺少供电网络 {name} 的焊盘、走线或实铺")
        nets.add(name)
    if not nets:
        yield "未读到 PWR 分组，请按原理图用 --power 指定电源。"
        return
    yield "供电复查 · 结果板，线宽含扇出，按实际负载追主干和回流"
    for net in sorted(nets, key=lambda n: (-pads[n], n)):
        w = widths[net]
        width = "未见走线"
        if w:
            lo, hi = min(w), max(w)
            width = f"{lo:g} mil" if lo == hi else f"{lo:g}–{hi:g} mil"
        area = "实铺 ID " + "/".join(sorted(filled[net], key=int)) if net in filled else "未见区域实铺"
        yield f"{net}  {pads[net]} 焊盘  {len(w)} 段  {width}  {area}"


def summary(counts):
    parts = []
    if counts["objects"] or not counts["plane"]:
        parts.append(f"{counts['filled']}/{counts['objects']}")
    if counts["plane"]:
        parts.append(f"负片 {counts['plane']} 片")
    return " + ".join(parts)


def compare(before, after):
    for net, layer in sorted(before.keys() | after.keys()):
        a = before.get((net, layer), Counter())
        b = after.get((net, layer), Counter())
        if a != b:
            yield f"{net}  ID {layer}  {summary(a)} → {summary(b)}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before")
    p.add_argument("after", nargs="?")
    p.add_argument("--pcb", help="原工程 PCB UUID")
    p.add_argument("--after-pcb", help="结果工程 PCB UUID")
    p.add_argument("--power", action="append", default=[], help="补查结果板的供电网络，可重复")
    a = p.parse_args()
    board = board_records(a.after if a.after else a.before, a.after_pcb if a.after else a.pcb,
                          (*POUR_TYPES, "NET", "PAD_NET", "LINE", "ARC"))
    current = fill_counts(board)
    print("EDA ID 1 顶层、2 底层、15 起为内层。正片为有填充的区数/总区数，负片单列填充片数。需另核源到负载路径、实铜及回流。")
    if a.after:
        changes = list(compare(inventory(a.before, a.pcb), current))
        print("\n".join(changes) if changes else "各网各层的区域计数一致，形状和供电能力待核。")
    else:
        for (n, layer), counts in sorted(current.items()):
            print(f"{n}  ID {layer}  {summary(counts)}")
    for note in supply_notes(board, current, a.power):
        print(note)


if __name__ == "__main__":
    main()
