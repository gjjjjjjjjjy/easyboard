"""功能框、图页和电路连线互相独立。"""
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import unittest

from easyboard.design.sch_draw import plan_drawing
from easyboard.design.sch_layout import REGIONS, plan_schematic
from easyboard.design.spec import DesignSpec, SpecError


class SheetGroups(unittest.TestCase):
    def setUp(self):
        self.symbol = json.loads((Path(__file__).parent / 'fixtures/stm32-min.symbols.json').read_text())['C1525']

    def board(self, labels):
        parts = [{"ref": f"C{i}", "lcsc": "C1525"} for i in range(len(labels))]
        blocks = [{"name": f"通道 {i}", "refs": [part["ref"]]} for i, part in enumerate(parts)]
        for block, name in zip(blocks, labels):
            if name is not None:
                block["sheet"] = name
        data = {"project": {"name": "test-sheet"}, "parts": parts, "blocks": blocks,
                "nets": {"3V3": [p["ref"]+".1" for p in parts], "GND": [p["ref"]+".2" for p in parts]}}
        return data, {p["ref"]: self.symbol for p in parts}

    def test_model_owns_membership(self):
        data, geom = self.board(["左机翼", "右机翼", "左机翼", "观察点", "右机翼"])
        spec = DesignSpec.from_dict(data)
        for planner in (plan_schematic, plan_drawing):
            pages = planner(spec, geom, spec.layout, spec.blocks)["pages"]
            self.assertEqual({p["name"]: {q["ref"] for q in p["parts"]} for p in pages},
                             {"左机翼": {"C0", "C2"}, "右机翼": {"C1", "C4"}, "观察点": {"C3"}})
            self.assertEqual([len(p["zones"]) for p in pages], [2, 2, 1])

    def test_legacy_pages_compact_without_dropping_frames(self):
        data, geom = self.board([None] * 36)
        data["schematic"] = {"layout": "pages"}
        spec = DesignSpec.from_dict(data)
        pages = plan_drawing(spec, geom, spec.layout, spec.blocks)["pages"]
        self.assertLess(len(pages), 36)
        self.assertEqual(Counter(p["ref"] for page in pages for p in page["parts"]), Counter(geom.keys()))
        self.assertEqual([z["title"] for page in pages for z in page["zones"]], [b[0] for b in spec.blocks])
        for page in pages:
            self.assertEqual(len(page["flags"]), 2 * len(page["parts"]))
            boxes = [(z["x"], z["y"], z["x"]+z["width"], z["y"]+z["height"]) for z in page["zones"]]
            for l, b, r, t in boxes:
                self.assertTrue(any(x <= l and y <= b and u >= r and v >= t for x, y, u, v in REGIONS))
            for (l, b, r, t), (x, y, u, v) in combinations(boxes, 2):
                self.assertTrue(r <= x or u <= l or t <= y or v <= b)

    def test_continuation_uses_distinct_names(self):
        data, geom = self.board(["测量"] * 36 + ["测量 · 2", "P1", None])
        spec = DesignSpec.from_dict(data)
        pages = plan_drawing(spec, geom, spec.layout, spec.blocks)["pages"]
        names = [p["name"] for p in pages]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreater(len(names), 4)
        self.assertEqual([p["ref"] for p in pages[names.index("测量 · 2")]["parts"]], ["C36"])

    def test_titles_are_not_electrical_identity(self):
        data, geom = self.board(["A", "B"])
        for block in data["blocks"]:
            block["name"] = "通道"
        data["nets"]["OUT"] = data["nets"].pop("3V3")
        spec = DesignSpec.from_dict(data)
        for page in plan_drawing(spec, geom, spec.layout, spec.blocks)["pages"]:
            self.assertEqual(len(page["parts"]), 1)
            self.assertEqual([w["net"] for w in page["wires"] if "net" in w], ["OUT"])

    def test_sheet_type(self):
        with self.assertRaisesRegex(SpecError, 'sheet'):
            DesignSpec.from_dict(self.board([4])[0])

    def test_detached_rows_keep_pin_connections(self):
        data, geom = self.board([None] * 12)
        data["blocks"] = [{"name": "通道", "refs": list(geom)}]
        data["nets"] = {"GND": data["nets"]["GND"]}
        spec = DesignSpec.from_dict(data)
        page, = plan_drawing(spec, geom, spec.layout, spec.blocks)["pages"]
        self.assertEqual(len(page["parts"]), 12)
        self.assertEqual(len(page["flags"]), 12)
        self.assertEqual(page["metrics"]["overlaps"], 0)
        self.assertEqual(page["metrics"]["wiresThroughParts"], 0)
        self.assertEqual(page["metrics"]["crossings"], 0)
        for part in page["parts"]:
            pin = next(q for q in geom[part["ref"]]["pins"] if str(q["pinNumber"]) == "2")
            point = [part["x"] + pin["x"], part["y"] + pin["y"]]
            self.assertIn(point, [w["line"][0] for w in page["wires"]])
