"""设计规格校验与网表核对的单元测试（不需要 EDA 客户端）。"""
import copy
import json
import unittest
from pathlib import Path

from easyboard.design.spec import DesignSpec, SpecError
from easyboard.verify.netlist import verify_netlist

ROOT = Path(__file__).resolve().parent.parent
SPEC = json.loads((ROOT / "examples/stm32-min/spec.json").read_text(encoding="utf-8"))
NETLIST = json.loads((ROOT / "tests/fixtures/stm32-min.enet").read_text(encoding="utf-8"))


class SpecTest(unittest.TestCase):
    def test_example_loads(self):
        s = DesignSpec.from_dict(SPEC)
        self.assertEqual(len(s.parts), 9)
        self.assertEqual(s.pins_by_ref()["U1"]["44"], "BOOT0")

    def test_absolute_placement_requires_fixed_board_origin(self):
        d = copy.deepcopy(SPEC)
        d["board"] = {"auto": True}
        d["pcb"] = {"placement": {"C1": {"atMm": [9.8, 13.25]}}}
        with self.assertRaisesRegex(SpecError, r"C1 的 atMm.*board.widthMm / board.heightMm"):
            DesignSpec.from_dict(d)
        d["board"] = {"widthMm": 45, "heightMm": 35}
        self.assertEqual(DesignSpec.from_dict(d).pcb_placement["C1"]["atMm"], [9.8, 13.25])

    def test_rejects_pin_in_two_nets(self):
        d = copy.deepcopy(SPEC)
        d["nets"]["GND"].append("U1.1")
        with self.assertRaises(SpecError) as cm:
            DesignSpec.from_dict(d)
        self.assertTrue(any("U1.1" in p for p in cm.exception.problems))

    def test_rejects_bad_project_name_and_unknown_ref(self):
        d = copy.deepcopy(SPEC)
        d["project"]["name"] = "demo 2"
        d["nets"]["LED"].append("Q9.1")
        with self.assertRaises(SpecError) as cm:
            DesignSpec.from_dict(d)
        self.assertEqual(len(cm.exception.problems), 2)


class NetlistTest(unittest.TestCase):
    def test_demo1_netlist_matches_spec(self):
        r = verify_netlist(NETLIST, DesignSpec.from_dict(SPEC))
        self.assertTrue(r["ok"], r)
        self.assertEqual((r["matched"], r["connections"]), (31, 31))

    def test_detects_swapped_pins(self):
        d = copy.deepcopy(SPEC)
        d["nets"]["SWDIO"] = ["U1.37", "H1.2"]
        d["nets"]["SWCLK"] = ["U1.34", "H1.3"]
        r = verify_netlist(NETLIST, DesignSpec.from_dict(d))
        self.assertFalse(r["ok"])
        self.assertEqual({m["net"] for m in r["mismatch"]}, {"SWDIO", "SWCLK"})

    def test_auto_named_local_net(self):
        """只用导线连接的局部网络由编辑器自动命名：不在 named 中时只核对连通关系。"""
        nl = copy.deepcopy(NETLIST)
        for comp in nl["components"].values():
            for pin in (comp.get("pinInfoMap") or {}).values():
                if pin.get("net") == "LED_K":
                    pin["net"] = "$1N12"
        spec = DesignSpec.from_dict(SPEC)
        self.assertTrue(verify_netlist(nl, spec, named=set(spec.nets) - {"LED_K"})["ok"])
        r = verify_netlist(nl, spec)
        self.assertEqual([m["net"] for m in r["mismatch"]], ["LED_K"])
        self.assertEqual(r["connections"] - r["matched"], len(spec.nets["LED_K"]))

    def test_detects_an_unwired_extra_component(self):
        nl = copy.deepcopy(NETLIST)
        nl["components"]["extra"] = {"props": {"Designator": "R99", "Supplier Part": "C25744"},
                                     "pins": {"1": "", "2": ""}}
        r = verify_netlist(nl, DesignSpec.from_dict(SPEC))
        self.assertFalse(r["ok"])
        self.assertEqual(r["unexpected"], [])
        self.assertEqual(r["unexpectedParts"], [{"ref": "R99", "got": "C25744"}])

    def test_detects_old_and_new_instances_of_same_designator(self):
        nl = copy.deepcopy(NETLIST)
        old = {"props": {"Designator": "R1", "Supplier Part": "C25804"}, "pins": {"1": "", "2": ""}}
        nl["components"] = {"old": old, **nl["components"]}
        r = verify_netlist(nl, DesignSpec.from_dict(SPEC))
        self.assertFalse(r["ok"])
        self.assertEqual(r["wrongPart"], [])
        self.assertEqual(r["duplicateParts"], [{"ref": "R1", "count": 2}])

    def test_detects_wrong_part(self):
        d = copy.deepcopy(SPEC)
        d["parts"][6]["lcsc"] = "C25804"
        r = verify_netlist(NETLIST, DesignSpec.from_dict(d))
        self.assertEqual(r["wrongPart"], [{"ref": "R1", "want": "C25804", "got": "C25744"}])


if __name__ == "__main__":
    unittest.main()
