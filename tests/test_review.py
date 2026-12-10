"""评审读取历史产物，并把实际引脚、规格与发版来源分开核对。"""
import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from easyboard.cli import main
from easyboard.design.spec import DesignSpec


class ReviewTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.spec = self.root / "spec.json"
        self.run = self.root / "runs" / "20261208-design"
        self.release = self.root / "runs" / "20261208-release" / "release"
        self.raw = {
            "project": {"name": "review-test", "board": "Board1"},
            "parts": [{"ref": "J1", "lcsc": "C165948"}, {"ref": "R6", "lcsc": "C25905"}],
            "nets": {"GND": ["J1.1", "R6.2"], "CC1": ["J1.A5", "R6.1"]},
            "noConnect": ["J1.A6"],
        }
        self.write(self.spec, self.raw)
        self.fingerprint = DesignSpec.load(self.spec).fingerprint
        self.write(self.run / "report.json", {
            "project": "review-test", "ok": True, "specSha256": self.fingerprint,
            "ids": {"boardName": "Board1_2", "pcbUuid": "pcb-7"},
        })
        self.write(self.run / "netlist.enet", {"components": {
            "port": {"props": {"Designator": "J1", "Supplier Part": "C165948"}, "pinInfoMap": {
                "first": {"number": "1", "net": "GND", "name": "GND"},
                "detect": {"number": "A5", "net": "", "name": "CC1"},
                "data": {"number": "A6", "net": "", "name": "DP1"},
            }},
            "resistor": {"props": {"Designator": "R6", "Supplier Part": "C25905"}, "pins": {"1": "", "2": ""}},
        }})
        self.write(self.run / "steps" / "25_differential_check.json", {"output": {}})
        self.write(self.release / "release.json", {"provenance": {
            "pcbUuid": "pcb-7", "buildRun": f"runs/{self.run.name}", "buildOk": True,
            "specMatchesBuild": True, "buildSpecSha256": self.fingerprint, "specSha256": self.fingerprint,
        }})
        for name in ("Board1_2_gerber.zip", "Board1_2_BOM.csv", "Board1_2_CPL.csv", "Board1_2.356a"):
            (self.release / name).touch()

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def command(self, *args, expected_status=0):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["review", *map(str, args), "--json"]), expected_status)
        return json.loads(out.getvalue())

    def test_route_comparison_shows_exchanged_opens_at_constant_error_count(self):
        from easyboard.review import compare_routing
        old = self.root/"older"
        report = json.loads((self.run/"report.json").read_text())
        self.write(old/"report.json",report)
        def save(run, net):
            issue={"errorType":"Connection Error","obj1":{"typeName":"SMD Pad","suffix":f"({net}): U1_18"},"net":net}
            self.write(run/"steps/26_pcb_route.json",{"output":{"status":{"state":"completed"},
                "drc":[{"name":"Connection Error","list":[{"name":net,"list":[issue]}]}]}})
        save(old,"GPIO15")
        save(self.run,"GPIO23")
        comp=self.command(self.run,"--compare-routing",old)["routingComparison"]
        self.assertEqual([(r["nets"],len(r["before"]),len(r["after"])) for r in comp["rows"]],
                         [(["GPIO15"],1,0),(["GPIO23"],0,1)])
        self.assertEqual(comp["rows"][1]["after"][0]["pads"],["U1_18"])
        report["ids"]["pcbUuid"]="unrelated"
        self.write(old/"report.json",report)
        with self.assertRaisesRegex(ValueError,"同一 PCB"):
            compare_routing(old,self.run)
        self.write(old/"steps/26_pcb_route.json",{"output":{"status":{"state":"timeout"},"drc":[]}})
        with self.assertRaisesRegex(ValueError,"已结束"):
            compare_routing(old,self.run)

    def test_draft_reads_connector_in_pin_order(self):
        result = self.command("--spec", self.spec)
        self.assertEqual(result["spec"]["state"], "draft")
        self.assertEqual(result["interfaces"]["J1"], [["1", "GND"], ["A5", "CC1"]])

    def test_draft_rejects_external_load_above_rail_budget(self):
        self.raw["nets"]["5V"] = self.raw["nets"].pop("CC1")
        self.raw["netProps"] = {"5V": {"currentMa": 40, "externalLoadMa": 50}}
        self.write(self.spec, self.raw)
        data = self.command("--spec", self.spec, expected_status=1)
        self.assertIn("L21", [i["code"] for i in data["spec"]["items"]])

    def test_draft_checks_actual_symbol_numbers_by_part_id(self):
        data = {**self.raw, "nets": {**self.raw["nets"], "CC1": ["J1.999", "R6.1"]}}
        data["noConnect"] = ["J1.A3"]
        self.write(self.spec, data)
        source = self.root / "symbol_geometry.json"
        self.write(source, {"name": "symbol_geometry", "output": {"C165948": {"pins": [
            {"pinNumber": "1", "pinName": "GND"}, {"pinNumber": "A5", "pinName": "CC1"},
            {"pinNumber": "A6", "pinName": "DP1"},
        ]}}})
        result = self.command("--spec", self.spec, "--symbols", source, expected_status=1)
        sym = result["symbols"]
        self.assertEqual(sym["checked"], ["J1"])
        self.assertEqual(sym["unchecked"], ["R6"])
        self.assertEqual(sym["pins"]["J1"], [["1", "GND"], ["A5", "CC1"], ["A6", "DP1"]])
        items = {i["code"]: i["pins"] for i in sym["items"]}
        self.assertEqual(items, {"L19": ["J1.A3"], "L20": ["J1.999"], "L15": ["J1.A5（CC1）"], "L16": ["J1.A6（DP1）"]})

    def test_observed_missing_pins_and_declared_nc_are_distinct(self):
        result = self.command(self.run, "--spec", self.spec, "--release", self.release, "--pins", "J1")
        self.assertEqual(result["board"], "Board1_2")
        self.assertEqual(result["spec"]["state"], "matched")
        self.assertEqual(result["release"]["state"], "matched")
        self.assertEqual(result["release"]["missing"], [])
        self.assertEqual(result["entirelyOpen"], ["R6"])
        opens = {p["pin"]: p for p in result["openPins"]}
        self.assertEqual(opens["J1.A5"]["expectedNet"], "CC1")
        self.assertTrue(opens["J1.A5"]["priority"])
        self.assertTrue(opens["J1.A6"]["intentionalOpen"])
        self.assertIn("differential_check", result["steps"])
        self.assertEqual(result["pins"]["J1"]["pins"][0]["net"], "GND")

    def test_stale_spec_and_wrong_board_release_cannot_supply_intent(self):
        stale = {**self.raw, "noConnect": ["J1.B6"]}
        self.write(self.spec, stale)
        metadata = self.release / "release.json"
        original = json.loads(metadata.read_text(encoding="utf-8"))
        self.write(metadata, {"provenance": {**original["provenance"], "pcbUuid": "other-pcb"}})
        (self.release / "Board1_2.356a").unlink()
        result = self.command(self.run, "--spec", self.spec, "--release", self.release)
        self.assertEqual(result["spec"]["state"], "different")
        self.assertEqual(result["release"]["state"], "different")
        self.assertEqual(result["release"]["missing"], ["IPC 网表"])
        self.assertEqual(result["unknownNoConnect"], [])
        self.assertNotIn("intentionalOpen", result["openPins"][0])
        self.assertNotIn("expectedNet", result["openPins"][0])

    def test_empty_failed_netlist_keeps_the_run_visible(self):
        self.write(self.run / "report.json", {"project": "review-test", "ok": False})
        self.write(self.run / "netlist.enet", {})
        result = self.command(self.run)
        self.assertFalse(result["buildOk"])
        self.assertEqual(result["netlistState"], "empty")

    def test_release_requires_explicit_design_run(self):
        err = StringIO()
        with redirect_stderr(err):
            ret = main(["review", "--spec", str(self.spec), "--release", str(self.release)])
        self.assertEqual(ret, 2)
        self.assertIn("--release", err.getvalue())


if __name__ == "__main__":
    unittest.main()
