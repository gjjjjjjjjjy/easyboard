"""紧凑输出须能定位原件，旧量值、缺证据和混版必须可见。"""
import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from easyboard.cli import main
from easyboard.review import render_review
from easyboard.review_trace import pin_trace, render_trace
from easyboard.design.physical_zones import inspect_zones


class TraceTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "build"
        self.run.mkdir()
        self.release = self.root / "export" / "release"
        self.release.mkdir(parents=True)
        self.write(self.run/"report.json", dict(ok=True, ids=dict(pcbUuid="pcb"), specSha256="test"))
        self.write(self.run/"netlist.enet", {"components": {
            "a": {"props": {"Designator": "J3"}, "pins": {"1": "CLK", "2": ""}},
            "b": {"props": {"Designator": "U4"}, "pinInfoMap": {
                "a": {"number": "5", "net": "CLK", "name": "IO5"},
                "b": {"number": "7", "net": "RX", "name": "BOOT_DATA"}}}}})
        self.write(self.release/"release.json", dict(provenance=dict(
            pcbUuid="pcb", buildRun=str(self.run), specSha256="test", buildSpecSha256="test",
            buildOk=True, specMatchesBuild=True)))
        (self.release/"test.356a").write_text("C IPC-D-356A\n317CLK              J3    -1    \n")
        self.pcb = dict(pads={
            "J3": {"pads": [dict(num="1", net="CLK")]},
            "U4": {"pads": [dict(num="5", net="CLK")]}},
            lines=[dict(net="CLK", layer=1, x0=0, y0=0, x1=100, y1=0, width=8)],
            vias=[dict(net="CLK")], arcNets=["CLK"])
        self.write(self.run/"critical-copper.json", self.pcb)

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def test_branched_net_and_deduplicated_selectors(self):
        rec = pin_trace(self.run, ["J3", "J3.1", "U4.7"])
        self.assertEqual(len(rec["pins"]), 3)
        self.assertEqual(rec["pins"][2]["name"], "BOOT_DATA")
        self.assertEqual(rec["nets"]["CLK"]["endpoints"], ["J3.1","U4.5"])
        self.assertEqual(rec["nets"]["CLK"]["copper"]["totalMm"], 2.54)
        self.assertTrue(rec["nets"]["CLK"]["hasArc"])
        self.assertNotIn("copper", rec["nets"]["RX"])
        self.assertNotIn("", rec["nets"])
        self.assertIn("另有圆弧", render_trace(rec))

    def test_new_release_measurement_and_missing_copper(self):
        rec = pin_trace(self.run, ["J3.1"], release=self.release)
        self.assertIsNone(rec["copperSource"])
        self.assertEqual(rec["pins"][0]["ipc"], "CLK")
        self.pcb["lines"][0]["x1"] = 200
        self.write(self.release.parent/"critical-copper.json", self.pcb)
        rec = pin_trace(self.run, ["J3.1"], release=self.release)
        self.assertEqual(rec["nets"]["CLK"]["copper"]["totalMm"], 5.08)
        self.pcb["pads"]["U4"]["pads"][0]["net"] = "RX"
        self.write(self.release.parent/"critical-copper.json", self.pcb)
        rec = pin_trace(self.run, ["J3.1"], release=self.release)
        self.assertNotIn("copper", rec["nets"]["CLK"])

    def test_reject_unrelated_release_and_unknown_pin(self):
        self.write(self.release/"release.json", dict(provenance=dict(
            pcbUuid="other", buildRun=str(self.run), buildSpecSha256="test")))
        with self.assertRaises(ValueError):
            pin_trace(self.run, ["J3.1"], release=self.release)
        with self.assertRaisesRegex(ValueError, "U4.2"):
            pin_trace(self.run, ["U4.2"])

    def test_trace_output_is_scoped_and_read_only(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(["review", str(self.run), "--trace", "U4.5", "--json"]), 0)
        self.assertEqual(len(json.loads(buf.getvalue())["pins"]), 1)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(main(["review", str(self.run), "--trace", "J3", "--finding", "a", "text"]), 2)
        self.assertFalse((self.run/"findings.json").exists())

    def test_duplicate_warnings_keep_positions_and_layer(self):
        pcb = dict(fills=[dict(net="GND", layer=n, polygon=[[0,0,"L",1,1]]) for n in (1,2,1)])
        pending = []
        z = inspect_zones(SimpleNamespace(net_props={}, routing={}), pcb, {}, pending)
        self.assertEqual(len(pending), 2)
        self.assertEqual(z["unreadableFills"][0],dict(net="GND",layer=1,indices=[0,2]))
        old = dict(pending=["a","b","a"], usbSpans=[], edgeGaps=[], nets={})
        doc = render_review(dict(critical=old, interfaces={}))
        self.assertEqual(doc.count("待核 a"), 1)
        self.assertIn("×2", doc)
        self.assertEqual(len(old["pending"]), 3)
