"""原位修改的多页对应规则（design/sch_pages.py）。"""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from easyboard.design.sch_layout import pack_zones
from easyboard.design.sch_pages import created_schematic_parts, plan_page_actions, summarize


def part(ref, x=0, y=0):
    return {"ref": ref, "x": x, "y": y, "rotation": 0}


def scan_page(name, uuid, *refs, broken=()):
    return {"name": name, "uuid": uuid, "parts": [{"ref": r, "id": f"{uuid}-{r}", "broken": r in broken} for r in refs]}


class PageActions(unittest.TestCase):
    def test_single_page_keeps_first_page_name(self):
        plan = [{"name": "P1", "parts": [part("U1", 10, 20), part("R1")]}]
        a = plan_page_actions([scan_page("Sheet1", "s1", "U1", "R1")], plan, single=True)
        self.assertEqual(a["pages"], [{"name": "Sheet1", "uuid": "s1", "action": "kept"}])
        self.assertEqual(plan[0]["name"], "Sheet1")
        self.assertEqual([m["ref"] for m in a["perPage"]["s1"]["move"]], ["U1", "R1"])
        self.assertEqual(a["perPage"]["s1"]["move"][0]["x"], 10)
        self.assertEqual(a["add"], [])
        self.assertTrue(a["perPage"]["s1"]["clear"])

    def test_multi_page_matches_by_name_and_moves_parts_across_pages(self):
        scan = [scan_page("电源", "a", "U2", "C1"), scan_page("MCU", "b", "U1", "C2")]
        plan = [{"name": "MCU", "parts": [part("U1"), part("C2"), part("C1")]}, {"name": "电源", "parts": [part("U2")]}]
        a = plan_page_actions(scan, plan, single=False)
        self.assertEqual([(p["name"], p["uuid"], p["action"]) for p in a["pages"]], [("MCU", "b", "kept"), ("电源", "a", "kept")])
        self.assertEqual(a["perPage"]["a"]["delete"], [{"ref": "C1", "id": "a-C1", "reason": "repaged"}])
        self.assertEqual([x["ref"] for x in a["add"]], ["C1"])
        self.assertEqual((a["add"][0]["pageName"], a["add"][0]["action"]), ("MCU", "repaged"))

    def test_zones_can_match_multiple_existing_pages(self):
        scan = [scan_page("P2", "p2", "R1"), scan_page("P1", "p1", "U1")]
        plan = [{"name": "P1", "parts": [part("U1")]}, {"name": "P2", "parts": [part("R1")]}]
        actions = plan_page_actions(scan, plan, single=True)
        self.assertEqual([(p["name"], p["uuid"]) for p in actions["pages"]], [("P1", "p1"), ("P2", "p2")])
        self.assertEqual([actions["perPage"][uuid]["move"][0]["ref"] for uuid in ("p1", "p2")], ["U1", "R1"])
        self.assertEqual(actions["add"], [])

    def test_zone_packing_uses_lower_region_then_starts_next_page(self):
        zones = [("MCU", 1100, 580), ("电源", 400, 160), ("调试", 450, 180)]
        self.assertEqual(list(pack_zones(zones)), [(0, 30, 220), (0, 30, 40), (1, 30, 620)])

    def test_oversized_zone_reports_which_block_needs_to_be_split(self):
        for width, height in [(1489, 160), (450, 600)]:
            with self.subTest(width=width, height=height), self.assertRaisesRegex(ValueError, "MCU.*请拆分功能块"):
                list(pack_zones([("电源", 400, 160), ("MCU", width, height)]))

    def test_both_page_modes_identify_all_oversized_functional_blocks(self):
        sizes = [("正常", 520, 390), ("USB-C 上行", 1590, 466), ("FE1.1S 核心", 1770, 458),
                 ("端口开关", 900, 700)]
        for separate in (True, False):
            with self.subTest(separate=separate), self.assertRaises(ValueError) as error:
                list(pack_zones(iter(sizes), separate_pages=separate))
            message = str(error.exception)
            self.assertNotIn("正常", message)
            for name, w, h in sizes[1:]:
                self.assertIn(f"「{name}」占用 {w} × {h}", message)

    def test_separate_pages_keep_centered_origins_in_requested_order(self):
        self.assertEqual(list(pack_zones([("大块", 1100, 580), ("小块", 400, 160)], separate_pages=True)),
                         [(0, 40, 215), (1, 390, 425)])

    def test_cli_replays_native_symbols_and_reports_unavailable_geometry(self):
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        from easyboard.cli import main
        root = Path(__file__).resolve().parents[1]
        symbols = json.loads((root / "tests/fixtures/stm32-min.symbols.json").read_text())
        with TemporaryDirectory() as tmp:
            spec = Path(tmp) / "spec.json"
            spec.write_text(json.dumps({"project": {"name": "page-trial"}, "board": {"auto": True},
                                       "schematic": {"layout": "pages"},
                                       "blocks": [{"name": "电源去耦", "refs": ["C1", "C2"]}],
                                       "parts": [{"ref": r, "lcsc": "C1525"} for r in ("C1", "C2")],
                                       "nets": {"3V3": ["C1.1", "C2.1"], "GND": ["C1.2", "C2.2"]}}))
            args = ["plan-pages", str(spec), "--symbols"]
            step = Path(tmp) / "05_symbol_geometry.json"
            step.write_text(json.dumps({"name": "symbol_geometry", "ok": True, "output": symbols}))
            text = StringIO()
            with redirect_stdout(text):
                self.assertEqual(main(args + [str(step)]), 0)
            self.assertIn("电源去耦", text.getvalue())
            del symbols["C1525"]
            step.write_text(json.dumps({"name": "symbol_geometry", "ok": True, "output": symbols}))
            text = StringIO()
            with redirect_stderr(text):
                self.assertEqual(main(args + [str(step)]), 2)
            self.assertIn("C1 (C1525)", text.getvalue())

    def test_new_block_reuses_generated_page_or_creates(self):
        scan = [scan_page("P1", "p1", "U1"), scan_page("旧块", "p2", "R9"), scan_page("用户页", "p3", "X1")]
        plan = [{"name": "P1", "parts": [part("U1")]}, {"name": "新块", "parts": [part("R9"), part("R10")]},
                {"name": "第三块", "parts": [part("D1")]}]
        a = plan_page_actions(scan, plan, single=False)
        acts = [(p["name"], p["uuid"], p["action"]) for p in a["pages"]]
        self.assertEqual(acts, [("P1", "p1", "kept"), ("新块", "p2", "rename"), ("第三块", None, "create")])
        self.assertEqual(a["keptNotInSpec"], ["X1"])                     # 用户页上的器件不动，该页不改名
        self.assertEqual(a["leftover"], [{"name": "用户页", "uuid": "p3", "emptied": False, "otherParts": ["X1"]}])
        self.assertFalse(a["perPage"]["p3"]["clear"])
        self.assertEqual(sorted((x["ref"], x["action"]) for x in a["add"]), [("D1", "added"), ("R10", "added")])

    def test_pages_to_zones_empties_generated_pages(self):
        scan = [scan_page("MCU", "a", "U1"), scan_page("电源", "b", "U2")]
        plan = [{"name": "P1", "parts": [part("U1"), part("U2")]}]
        a = plan_page_actions(scan, plan, single=True)
        self.assertEqual(a["leftover"], [{"name": "电源", "uuid": "b", "emptied": True, "otherParts": []}])
        self.assertTrue(a["perPage"]["b"]["clear"])
        self.assertEqual([(x["ref"], x["action"], x["pageName"]) for x in a["add"]], [("U2", "repaged", "MCU")])
        self.assertIn("已清空", summarize(a))

    def test_broken_and_duplicate(self):
        scan = [scan_page("A", "a", "U1"), scan_page("B", "b", "U1", "R1", broken=("R1",))]
        plan = [{"name": "B", "parts": [part("U1"), part("R1")]}, {"name": "A", "parts": []}]
        a = plan_page_actions(scan, plan, single=False)
        self.assertEqual(a["perPage"]["a"]["delete"], [{"ref": "U1", "id": "a-U1", "reason": "duplicate"}])
        self.assertEqual([m["ref"] for m in a["perPage"]["b"]["move"]], ["U1"])
        self.assertEqual([(x["ref"], x["action"]) for x in a["add"]], [("R1", "readded")])

    def test_replaced_part_is_readded_with_new_lcsc(self):
        # 规格里把 R1 从 0402 换成 1206：读回编号不同的删除后按新料号重放；读不出编号的不当作换料
        scan = [{"name": "P1", "uuid": "p", "parts": [{"ref": "R1", "id": "p-R1", "broken": False, "lcsc": "C25079"},
                                                     {"ref": "U1", "id": "p-U1", "broken": False, "lcsc": None},
                                                     {"ref": "C1", "id": "p-C1", "broken": False, "lcsc": "C1525"}]}]
        plan = [{"name": "P1", "parts": [part("R1"), part("U1"), part("C1")]}]
        a = plan_page_actions(scan, plan, single=True, want_lcsc={"R1": "C17909", "U1": "C8963", "C1": "C1525"})
        self.assertEqual(a["perPage"]["p"]["delete"], [{"ref": "R1", "id": "p-R1", "reason": "replaced", "from": "C25079", "to": "C17909"}])
        self.assertEqual(sorted(m["ref"] for m in a["perPage"]["p"]["move"]), ["C1", "U1"])
        self.assertEqual([(x["ref"], x["action"]) for x in a["add"]], [("R1", "replaced")])
        self.assertIn("换料 1", summarize(a))
        same = plan_page_actions(scan, plan, single=True)          # 不给规格编号：不检查换料
        self.assertEqual(same["add"], [])

    def test_spec_removal_uses_matching_primitive_id(self):
        scan = [scan_page("P1", "p1", "U1", "C21"), scan_page("手工页", "custom", "C21", "C22")]
        plan = [{"name": "P1", "parts": [part("U1")]}]
        known = {("C21", "p1-C21"), ("C22", "different-id")}
        actions = plan_page_actions(scan, plan, single=True, created_parts=known)
        self.assertEqual(actions["perPage"]["p1"]["delete"],
                         [{"ref": "C21", "id": "p1-C21", "reason": "removed"}])
        self.assertEqual(actions["perPage"]["custom"]["delete"], [])
        self.assertFalse(actions["perPage"]["custom"]["clear"])
        self.assertEqual(actions["keptNotInSpec"], ["C21", "C22"])

    def test_creation_records_use_the_board_and_actual_designator(self):
        ids = {"projectUuid": "project", "schematicUuid": "schematic", "pcbUuid": "pcb"}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            runs = [
                ("create", ids, "place_parts", [{"ref": "U1", "primitiveId": "new-u1"}]),
                ("modify", ids, "sch_refresh", [
                    {"ref": "C21", "primitiveId": "new-cap", "action": "added"},
                    {"ref": "C22", "designator": "C23", "primitiveId": "renumbered", "action": "replaced"},
                    {"ref": "U8", "primitiveId": "manual", "action": "moved"},
                    {"ref": "C24", "primitiveId": "failed", "action": "added", "error": "write failed"},
                ]),
                ("separate-board", {**ids, "pcbUuid": "other-pcb"}, "place_parts",
                 [{"ref": "C21", "primitiveId": "another-board"}]),
            ]
            for name, recorded_ids, step, placed in runs:
                run = root / name
                (run / "steps").mkdir(parents=True)
                report = {"ids": recorded_ids, "steps": [{"name": step}]}
                (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
                (run / "steps" / f"01_{step}.json").write_text(json.dumps({"output": {"placed": placed}}), encoding="utf-8")
            self.assertEqual(created_schematic_parts(root, ids),
                             {("U1", "new-u1"), ("C21", "new-cap"), ("C23", "renumbered")})

    def test_empty_project_page_created(self):
        a = plan_page_actions([], [{"name": "P1", "parts": [part("U1")]}], single=True)
        self.assertEqual(a["pages"], [{"name": "P1", "uuid": None, "action": "create"}])
        self.assertEqual([(x["ref"], x["action"]) for x in a["add"]], [("U1", "added")])


if __name__ == "__main__":
    unittest.main()
