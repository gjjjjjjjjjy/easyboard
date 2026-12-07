"""原位修改的多页对应规则（design/sch_pages.py）。"""
import unittest

from easyboard.design.sch_pages import plan_page_actions, summarize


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

    def test_empty_project_page_created(self):
        a = plan_page_actions([], [{"name": "P1", "parts": [part("U1")]}], single=True)
        self.assertEqual(a["pages"], [{"name": "P1", "uuid": None, "action": "create"}])
        self.assertEqual([(x["ref"], x["action"]) for x in a["add"]], [("U1", "added")])


if __name__ == "__main__":
    unittest.main()
