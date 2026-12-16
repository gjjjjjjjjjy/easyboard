"""只读核对原生 .epro2/.epcb2 的铺铜对象与已保存的面填充记录。层号为 EDA ID。"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from zipfile import ZipFile


def read_board(path, pcb, kinds):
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
    for line in data.decode("utf-8-sig").split("\n"):
        line = line.rstrip("\r").removesuffix("|")
        if not line:
            continue
        head, _, body = line.partition("|" * 2)
        record = json.loads(head)
        kind = record["type"]
        if kind == "DOCHEAD":
            doc = json.loads(body)
            active = None
            if doc["docType"] == "PCB":
                active = documents.setdefault(doc["uuid"], {k: {} for k in kinds})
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


def inventory(path, pcb=None):
    current = board_records(path, pcb, ("POUR", "POURED", "LAYER", "LAYER_FILL"))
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
    a = p.parse_args()
    first = inventory(a.before, a.pcb)
    print("EDA ID 1 顶层、2 底层、15 起为内层。正片为有填充的区数/总区数，负片单列填充片数。需另核源到负载路径、实铜及回流。")
    if a.after:
        changes = list(compare(first, inventory(a.after, a.after_pcb)))
        print("\n".join(changes) if changes else "各网各层的区域计数一致，形状和供电能力待核。")
    else:
        for (n, layer), counts in sorted(first.items()):
            print(f"{n}  ID {layer}  {summary(counts)}")


if __name__ == "__main__":
    main()
