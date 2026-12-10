"""未接引脚核对（lint L14 / floating_pins L15、L16、规格 noConnect）与原理图 DRC 计数。不需要 EDA 客户端。

来源：一块 Type-C 充电板的规格写了 CC 下拉电阻却没写进 nets，CC1 / CC2 与 USB 座的 GND 脚都悬空，
网表核对（只比对规格里写了的连接）与 DRC 全过，编辑器的 19 个悬空引脚警告被汇总成「CHECKFLOATPIN: 1」。"""
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from easyboard import pipeline
from easyboard.design.lint import floating_pins, lint
from easyboard.design.spec import DesignSpec, SpecError
from easyboard.verify.layout import summarize_sch_drc

BASE = {
    "project": {"name": "usbc-test"},
    "board": {"widthMm": 30, "heightMm": 20},
    "parts": [{"ref": "J1", "lcsc": "C165948"}, {"ref": "R6", "lcsc": "C25905"}, {"ref": "R7", "lcsc": "C25905"},
              {"ref": "C4", "lcsc": "C52923"}],
    "nets": {"5V": ["J1.A4B9", "J1.B4A9", "C4.1"], "GND": ["J1.1", "C4.2"]},
    "netProps": {"5V": {"kind": "power", "currentMa": 300}},
}
USBC = [("A1B12", "GND"), ("A4B9", "VBUS"), ("A5", "CC1"), ("A6", "DP1"), ("B5", "CC2"), ("B4A9", "VBUS"), ("B1A12", "GND"), ("1", "EH")]
GEOM = {"J1": {"pins": [{"pinNumber": n, "pinName": m} for n, m in USBC]},
        "R6": {"pins": [{"pinNumber": "1", "pinName": "1"}, {"pinNumber": "2", "pinName": "2"}]},
        "R7": {"pins": [{"pinNumber": "1", "pinName": "1"}, {"pinNumber": "2", "pinName": "2"}]},
        "C4": {"pins": [{"pinNumber": "1", "pinName": "1"}, {"pinNumber": "2", "pinName": "2"}]}}


class FloatingPinsTest(unittest.TestCase):
    def test_part_without_any_net_is_lint_error(self):
        items = lint(DesignSpec.from_dict(BASE))
        l14 = [i for i in items if i["code"] == "L14"]
        self.assertEqual([i["level"] for i in l14], ["error"])
        self.assertIn("R6、R7", l14[0]["message"])

    def test_missing_cc_and_ground_pins_are_errors(self):
        items = floating_pins(DesignSpec.from_dict(BASE), GEOM)
        err = next(i for i in items if i["code"] == "L15")
        self.assertEqual(err["level"], "error")
        self.assertEqual(err["pins"], ["J1.A1B12（GND）", "J1.A5（CC1）", "J1.B5（CC2）", "J1.B1A12（GND）",
                                       "R6.1", "R6.2", "R7.1", "R7.2"])
        warn = next(i for i in items if i["code"] == "L16")
        self.assertEqual((warn["level"], warn["pins"]), ("warn", ["J1.A6（DP1）"]))

    def test_new_build_checks_required_pins_before_creating_project_or_board(self):
        data = copy.deepcopy(BASE)
        data["nets"]["GND"] += ["R6.2", "R7.2"]
        symbols = {part["lcsc"]: GEOM[part["ref"]] for part in data["parts"]}
        for target, layers in (("new-project", 4), ("new-board", 6)):
            with self.subTest(target=target, layers=layers), TemporaryDirectory() as temporary:
                data["board"]["layers"] = layers
                spec = DesignSpec.from_dict(data)
                root = Path(temporary)
                if target == "new-board":
                    project = root / spec.name
                    project.mkdir()
                    (project / f"{spec.name}.eprj3").touch()
                cli = MagicMock()
                cli.executable = "lceda"
                cli.version.return_value = "4.1.126"
                cli.doctor.return_value = {}
                cli.run.return_value = {"mode": "HALF_OFFLINE"}
                session = cli.session.return_value.__enter__.return_value
                session.id = "test-session"
                read_only = {"resolve_parts": {c: {} for c in symbols}, "symbol_geometry": symbols}
                session.invoke.side_effect = lambda name, args, *timeout: read_only[name]
                with patch.object(pipeline, "default_project_root", return_value=root):
                    report = pipeline.build(spec, cli, root / "runs", target_mode=target)
                self.assertFalse(report["ok"])
                self.assertIn("L15", report["error"])
                self.assertTrue(any(item["code"] == "L15" for item in report["floatingPins"]))
                self.assertEqual([call.args[0] for call in session.invoke.call_args_list],
                                 ["resolve_parts", "symbol_geometry"])
                self.assertNotIn("ids", report)

    def test_fixed_spec_with_no_connect_is_clean(self):
        d = copy.deepcopy(BASE)
        d["nets"].update({"CC1": ["J1.A5", "R6.1"], "CC2": ["J1.B5", "R7.1"]})
        d["nets"]["GND"] += ["J1.A1B12", "J1.B1A12", "R6.2", "R7.2"]
        d["noConnect"] = ["J1.A6"]
        spec = DesignSpec.from_dict(d)
        self.assertEqual(floating_pins(spec, GEOM), [])
        self.assertFalse([i for i in lint(spec) if i["code"] == "L14"])

    def test_no_connect_cannot_hide_required_pins_or_use_a_nonexistent_number(self):
        d = copy.deepcopy(BASE)
        d["noConnect"] = ["J1.A5", "J1.A1B12", "J1.999", "R6.1", "J1.A6"]
        items = {i["code"]: i for i in floating_pins(DesignSpec.from_dict(d), GEOM)}
        self.assertEqual(items["L15"]["level"], "error")
        self.assertTrue({"J1.A5（CC1）", "J1.A1B12（GND）", "R6.1"} <= set(items["L15"]["pins"]))
        self.assertEqual(items["L19"]["pins"], ["J1.999"])
        self.assertNotIn("L16", items)

    def test_no_connect_must_not_overlap_nets(self):
        d = copy.deepcopy(BASE)
        d["noConnect"] = ["J1.A4B9", "X9.1"]
        with self.assertRaises(SpecError) as cm:
            DesignSpec.from_dict(d)
        self.assertEqual(len(cm.exception.problems), 2)

    def test_external_3v3_mode_requires_real_separate_source_and_explicit_nc(self):
        from easyboard.design.spec import Part
        spec = DesignSpec("hub", "", (50, 50), [Part("U1", "C9359"), Part("U2", "C51118")],
                          {"rail": ["U1.21", "U2.5"]}, no_connect={"U1.20"})
        geometry = {"U1": {"pins": [{"pinNumber": str(n), "pinName": k} for n, k in
                                     [(20, "VDD5"), (21, "VD33F"), (1, "VSS")]]}}
        geometry["U2"] = {"pins": [{"pinNumber": "5", "pinName": "VOUT"}]}
        for source, value, required in [("U1", 3.3, True), ("U2", 5, True), ("J9", 3.3, True), ("U2", 3.3, False)]:
            spec.net_props["rail"] = {"source": source, "voltageV": value}
            pins = next(i["pins"] for i in floating_pins(spec, geometry) if i["code"] == "L15")
            diagnostic = [pin for pin in pins if pin.startswith("U1.20（VDD5）")]
            self.assertEqual(bool(diagnostic), required)
            if required:
                self.assertIn(f"source={source}", diagnostic[0])
            self.assertIn("U1.1（VSS）", pins)
        spec.no_connect.clear()
        self.assertIn("U1.20（VDD5）", floating_pins(spec, geometry)[0]["pins"])

    def test_high_speed_hub_pair_coverage_uses_symbol_polarity_and_actual_nets(self):
        from easyboard.design.spec import Part, DifferentialPair
        for sku, p, m in [("C9359", "DP1", "DM1"), ("C220747", "USBDP_DN1/PRT_DIS_P1", "USBDM_DN1/PRT_DIS_M1"),
                          ("C633333", "USBDP_UP", "USBDM_UP")]:
            spec = DesignSpec("hub", "", (50, 50), [Part("HUB", sku)], {"foo": ["HUB.5"], "bar": ["HUB.4"]})
            geometry = {"HUB": {"pins": [{"pinNumber": "5", "pinName": p}, {"pinNumber": "4", "pinName": m}]}}
            spec.differential_pairs = [DifferentialPair("reversed", "bar", "foo", 1)]
            self.assertEqual([i["pins"] for i in floating_pins(spec, geometry) if i["code"] == "L22"], [["HUB.5", "HUB.4"]])
            spec.differential_pairs = [DifferentialPair("declared", "foo", "bar", 1)]
            self.assertEqual(floating_pins(spec, geometry), [])
            spec.nets = {"disable": ["HUB.5", "HUB.4"]}
            self.assertEqual(floating_pins(spec, geometry), [])

    def test_hub_scope_continues_across_two_series_parts_to_both_connector_orientations(self):
        from easyboard.design.spec import Part, DifferentialPair
        parts=[Part(r,sku) for r,sku in (("U1","C9359"),("R1","C1"),("R2","C1"),("J1","C2"))]
        nets={"xp":["U1.16","R1.2"], "xn":["U1.15","R2.2"],
              "yp":["J1.A6","J1.B6","R1.1"],"yn":["J1.A7","J1.B7","R2.1"]}
        spec=DesignSpec("hub","",(50,50),parts,nets)
        spec.differential_pairs=[DifferentialPair("controller","xp","xn",1)]
        geo={ref:{"pins":[{"pinNumber":num,"pinName":name} for num,name in pins]} for ref,pins in
             (("U1",[("16","DPU"),("15","DMU")]),("R1",[("1","1"),("2","2")]),("R2",[("1","1"),("2","2")]),
              ("J1",[("A6","DP1"),("B6","DP2"),("A7","DN1"),("B7","DN2")]))}
        row,=[x for x in floating_pins(spec,geo) if x["code"]=="L22"]
        self.assertEqual(set(row["pins"]),{"J1.A6","J1.A7","J1.B6","J1.B7"})
        spec.differential_pairs.append(DifferentialPair("connector","yp","yn",1))
        self.assertEqual(floating_pins(spec,geo),[])
        spec.differential_pairs.pop()
        spec.net_props["yp"]={"kind":"power"}
        self.assertEqual(floating_pins(spec,geo),[])

    def test_mcu_with_flow_through_esd_does_not_omit_usb_c_launch(self):
        from easyboard.design.spec import Part, DifferentialPair
        nets={"a":["J1.A6","J1.B6","U7.1"],"b":["J1.A7","J1.B7","U7.3"],
              "xp":["U7.6","U3.1"],"xn":["U7.4","U3.2"]}
        spec=DesignSpec("fs","",(40,40),[Part("J1","C1"),Part("U7","C2"),Part("U3","C3")],nets)
        sym={"J1":{"pins":[{"pinNumber":n,"pinName":s} for n,s in
                            [("A6","DP1"),("B6","DP2"),("A7","DN1"),("B7","DN2")]]}}
        spec.differential_pairs=[DifferentialPair("protected","xp","xn",1)]
        row,=[x for x in floating_pins(spec,sym) if x["code"]=="L22"]
        self.assertEqual(set(row["pins"]),{"J1.A6","J1.B6","J1.A7","J1.B7"})
        spec.differential_pairs.append(DifferentialPair("launch","a","b",1))
        self.assertFalse(floating_pins(spec,sym))

    def test_power_pin_name_variants(self):
        from easyboard.design.lint import MUST_CONNECT
        for name in ("GND", "AGND", "VSS_1", "VDD", "VDDA", "VCC2", "VBUS", "CC1", "CC"):
            self.assertTrue(MUST_CONNECT.match(name), name)
        for name in ("DP1", "SBU1", "CHRG#", "EH", "NC", "VT", "CE", "1"):
            self.assertIsNone(MUST_CONNECT.match(name), name)

    def test_sch_drc_counts_each_floating_pin(self):
        drc = [{"type": "warn", "rule": "CHECKFLOATPIN", "primitives": [f"p{i}" for i in range(19)]}]
        self.assertEqual(summarize_sch_drc(drc)["byTypeRule"], {"warn:CHECKFLOATPIN": 19})


if __name__ == "__main__":
    unittest.main()
