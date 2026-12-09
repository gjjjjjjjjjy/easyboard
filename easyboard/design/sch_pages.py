"""原位修改（modify）的多页原理图对应：已有图页 ↔ 规划图页，以及每个器件怎么处理。纯函数，不连接编辑器，可单独测试。

输入
  scan：`sch_scan` 读回的已有图页 [{name, uuid, parts: [{ref, id, broken, lcsc}]}]（按图页顺序）
  plan_pages：排布规划的图页 [{name, parts: [{ref, x, y, rotation, ...}]}]
规则
  1 图页对应：同名的已有图页直接对应；其余规划图页依次复用「没有规格外器件」的已有图页（改名），仍不够就新建。
    允许沿用首个页名且实际只有一张规划图页时，沿用已有的首个页名。含有未确认归属的规格外器件的图页保留。
  2 器件：在规划图页上、器件引用完好的就地移动（保留对象与唯一 ID，PCB 关联不变）；
    在别的图页上的删除后在规划图页重新放置（repaged，PCB 中按新器件导入）；引用丢失的删除后重放（readded）；
    读回的立创编号与规格不同（规格里换了料）的删除后按新料号重放（replaced）；读不出编号的不当作换料；
    同一位号出现多次时只保留规划图页上的第一个；规格里有、哪页都没有的新增（added）。
    按同一块板的运行记录确认由程序创建的器件，撤出规格后按原图元 ID 删除（removed）。
  3 清理：对应到规划的图页删除旧的导线、电源 / 地符号、分区框与文字后重画；没有对应的已有图页，
    移走规格器件后若已没有其他器件，同样清掉生成的绘图元素（emptied，图页本身保留）；还有规格外器件的只移走规格器件，其余不动并报告。
"""
from __future__ import annotations

import json
from pathlib import Path


def created_schematic_parts(run_root: Path, ids: dict) -> set[tuple[str, str]]:
    """按同一板的运行记录读取程序放置过的 (位号, 图元 ID)。就地移动不改变归属。"""
    keys = ("projectUuid", "schematicUuid", "pcbUuid")
    target = tuple(ids[k] for k in keys)
    created = set()
    for path in run_root.glob("*/report.json"):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        recorded = report.get("ids", {})
        if tuple(recorded.get(k) for k in keys) != target:
            continue
        for number, step in enumerate(report["steps"], start=1):
            name = step["name"]
            if name not in ("place_parts", "sch_refresh"):
                continue
            step_path = path.parent / "steps" / f"{number:02d}_{name}.json"
            try:
                output = json.loads(step_path.read_text(encoding="utf-8")).get("output")
            except (OSError, ValueError):
                continue
            if not isinstance(output, dict):
                continue
            for part in output.get("placed", []):
                if not part.get("primitiveId") or "error" in part:
                    continue
                if name == "place_parts" or part.get("action") in ("added", "repaged", "readded", "replaced"):
                    ref = part["designator"] if "designator" in part else part["ref"]
                    if ref:
                        created.add((ref, part["primitiveId"]))
    return created


def plan_page_actions(scan: list[dict], plan_pages: list[dict], single: bool, want_lcsc: dict | None = None,
                      created_parts: set[tuple[str, str]] | None = None) -> dict:
    """want_lcsc 为规格料号，created_parts 为同一块板中由程序放置的器件。"""
    want_lcsc = want_lcsc or {}
    spec_refs = {p["ref"] for pg in plan_pages for p in pg["parts"]}
    removed = {(p["ref"], p["id"]) for pg in scan for p in pg["parts"]
               if p["ref"] not in spec_refs and created_parts is not None and (p["ref"], p["id"]) in created_parts}
    other = {pg["uuid"]: [p["ref"] for p in pg["parts"] if p["ref"] not in spec_refs and (p["ref"], p["id"]) not in removed]
             for pg in scan}
    pages: list[dict] = []          # 规划图页 → 已有图页
    used: set[str] = set()
    if single and len(plan_pages) == 1:
        if scan:
            plan_pages[0]["name"] = scan[0]["name"]
            pages.append({"name": scan[0]["name"], "uuid": scan[0]["uuid"], "action": "kept"})
            used.add(scan[0]["uuid"])
        else:
            pages.append({"name": plan_pages[0]["name"], "uuid": None, "action": "create"})
    else:
        by_name = {pg["name"]: pg for pg in scan}
        pending = []
        for pg in plan_pages:
            hit = by_name.get(pg["name"])
            if hit and hit["uuid"] not in used:
                pages.append({"name": pg["name"], "uuid": hit["uuid"], "action": "kept"})
                used.add(hit["uuid"])
            else:
                pages.append(None)
                pending.append(len(pages) - 1)
        spare = [pg for pg in scan if pg["uuid"] not in used and not other[pg["uuid"]]]
        for i in pending:
            name = plan_pages[i]["name"]
            if spare:
                pg = spare.pop(0)
                pages[i] = {"name": name, "uuid": pg["uuid"], "action": "rename", "from": pg["name"]}
                used.add(pg["uuid"])
            else:
                pages[i] = {"name": name, "uuid": None, "action": "create"}
    planned_page = {p["ref"]: pages[i]["name"] for i, pg in enumerate(plan_pages) for p in pg["parts"]}
    target = {p["ref"]: p for pg in plan_pages for p in pg["parts"]}
    uuid_to_plan = {m["uuid"]: m["name"] for m in pages if m["uuid"]}

    per_page: dict[str, dict] = {}
    kept: set[str] = set()
    moved_away: set[str] = set()
    broken: set[str] = set()
    replaced: set[str] = set()
    for pg in scan:
        mapped = uuid_to_plan.get(pg["uuid"])
        act = {"name": pg["name"], "clear": bool(mapped) or not other[pg["uuid"]], "move": [], "delete": []}
        for p in pg["parts"]:
            ref = p["ref"]
            if ref not in spec_refs:
                if (ref, p["id"]) in removed:
                    act["delete"].append({"ref": ref, "id": p["id"], "reason": "removed"})
                continue
            if p.get("broken"):
                act["delete"].append({"ref": ref, "id": p["id"], "reason": "broken"})
                broken.add(ref)
            elif p.get("lcsc") and want_lcsc.get(ref) and p["lcsc"] != want_lcsc[ref]:
                act["delete"].append({"ref": ref, "id": p["id"], "reason": "replaced", "from": p["lcsc"], "to": want_lcsc[ref]})
                replaced.add(ref)
            elif mapped and planned_page[ref] == mapped and ref not in kept:
                t = target[ref]
                act["move"].append({"ref": ref, "id": p["id"], "x": t["x"], "y": t["y"], "rotation": t.get("rotation", 0)})
                kept.add(ref)
            else:
                act["delete"].append({"ref": ref, "id": p["id"], "reason": "duplicate" if ref in kept else "repaged"})
                moved_away.add(ref)
        per_page[pg["uuid"]] = act
    # 规划图页上已就地保留的器件，若在更早扫描的图页上也有一份，那一份已标为 repaged，这里改成 duplicate
    for act in per_page.values():
        for d in act["delete"]:
            if d["reason"] == "repaged" and d["ref"] in kept:
                d["reason"] = "duplicate"
    add = []
    for ref, t in target.items():
        if ref in kept:
            continue
        action = "readded" if ref in broken else "replaced" if ref in replaced else "repaged" if ref in moved_away else "added"
        add.append({**t, "pageName": planned_page[ref], "action": action})
    leftover = [{"name": pg["name"], "uuid": pg["uuid"], "emptied": not other[pg["uuid"]], "otherParts": other[pg["uuid"]]}
                for pg in scan if pg["uuid"] not in used]
    kept_not_in_spec = sorted({r for refs in other.values() for r in refs})
    return {"pages": pages, "perPage": per_page, "add": add, "leftover": leftover, "keptNotInSpec": kept_not_in_spec}


def summarize(actions: dict) -> str:
    pages = actions["pages"]
    parts = []
    for kind, label in (("rename", "改名"), ("create", "新建")):
        names = [p["name"] for p in pages if p["action"] == kind]
        if names:
            parts.append(f"{label} {names}")
    moved = sum(len(a["move"]) for a in actions["perPage"].values())
    by = {}
    for a in actions["add"]:
        by[a["action"]] = by.get(a["action"], 0) + 1
    out = f"图页 {len(pages)}（" + ("；".join(parts) or "沿用") + f"）；就地移动 {moved}"
    out += "".join(f"，{ {'added': '新增', 'repaged': '换页', 'readded': '重放', 'replaced': '换料'}[k]} {v}" for k, v in sorted(by.items()))
    removed = [q["ref"] for act in actions["perPage"].values() for q in act["delete"] if q["reason"] == "removed"]
    if removed:
        out += f"；移除旧版器件 {sorted(removed)}"
    empt = [p["name"] for p in actions["leftover"] if p["emptied"]]
    keep = [p["name"] for p in actions["leftover"] if not p["emptied"]]
    if empt:
        out += f"；规划外图页已清空 {empt}（图页保留，可手动删除）"
    if keep:
        out += f"；规划外图页含规格外器件、未清理 {keep}"
    return out
