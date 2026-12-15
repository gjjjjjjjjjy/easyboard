"""独立阶段使用真实 STM32 网表与器件资料，编辑器写入由测试会话记录。"""
import io
import json
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from easyboard import pipeline
from easyboard.cli import main
from easyboard.design.spec import DesignSpec
from easyboard.release import provenance
from easyboard.verify.netlist import netlist_pins

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "examples/stm32-min/spec.json"


def fixture(suffix):
    return json.loads((ROOT / "tests/fixtures" / ("stm32-min." + suffix)).read_text())


class StageTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory()))
        for module in ("easyboard.cli", "easyboard.pipeline"):
            stack.enter_context(patch(module + ".default_project_root", return_value=self.root))
        stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(redirect_stderr(io.StringIO()))
        # 网表回放固定使用当时导出的器件和连接，示例规格可以继续演进。
        netlist = fixture("enet")
        pins, parts = netlist_pins(netlist)
        nets = {}
        for ref, contacts in pins.items():
            for number, net in contacts.items():
                if net:
                    nets.setdefault(net, []).append(f"{ref}.{number}")
        self.spec = DesignSpec.from_dict({
            "project": {"name": "demo1", "board": "stm32-min"},
            "schematic": {"layout": "zones"},
            "parts": [{"ref": ref, "lcsc": code} for ref, code in parts.items()],
            "nets": nets, "pinNames": {"U1": {"2": "PC13"}}})
        project = self.root / self.spec.name
        project.mkdir()
        (project / (project.name + ".eprj3")).touch()
        self.cli = MagicMock()
        self.session = self.cli.session.return_value.__enter__.return_value
        self.pcb = {"outline": [10, 20, 1210, 1220], "graphics": 0, "lines": [], "vias": [],
                    "pads": {r: {"x": 25, "y": 30, "lcsc": parts[r], "pads": [
                        {"num": n, "net": net, "x": 25, "y": 30} for n, net in pp.items()]}
                             for r, pp in pins.items()}}
        self.responses = {
            "find_board": dict(boardName=self.spec.board_name, pageName="p1", schematicName="sch",
                               projectUuid="proj", pageUuid="page", pcbUuid="pcb", schematicUuid="sch"),
            "resolve_parts": fixture("parts.json"), "symbol_geometry": fixture("symbols.json"),
            "pcb_stackup": {"copper": [1, 2]},
            "pcb_pads": self.pcb,
            "pcb_import": {"imported": True, "components": [{"ref": r, "lcsc": p} for r, p in parts.items()]},
            "pcb_repour": {"fills": [], "deleted": 0, "drc": []},
            "pcb_route": {"routed": {"lines": [], "vias": []}, "fills": [{"net":"GND", "layer":1,"fillCount":2}], "drc": [], "status": {"state": "completed"}}}
        self.calls = {}

        def invoke(name, args, *timeout):
            self.calls[name] = args
            return self.responses[name]

        self.session.invoke.side_effect = invoke
        self.sch = stack.enter_context(patch.object(pipeline, "schematic_check", return_value={
            "netlistText": json.dumps(netlist), "drc": [], "consistent": {"ok": True},
            "componentChecks": [{"name": "p1", "checkedCount": len(parts), "overlaps": [], "uncheckedComponents": []}]}))
        self.mocks = {name: stack.enter_context(patch.object(pipeline, name)) for name in (
            "run_datasheet", "run_sim", "run_release", "run_pcb", "run_fp_slots", "plan_routing",
            "run_stitch", "run_differential_check", "render_routed_png", "refresh_schematic")}
        self.mocks["refresh_schematic"].return_value = (set(), [])

    def execute(self, stage):
        r = pipeline.modify(self.spec, self.cli, self.root / "runs", stage=stage)
        self.assertEqual(r["stage"], stage)
        self.assertTrue(r["netlist"]["ok"], r)
        self.assertIn("derating", r)
        self.mocks["run_sim"].assert_called_once()
        self.mocks["run_datasheet"].assert_called_once()
        self.mocks["run_release"].assert_not_called()
        if stage != "schematic":
            self.mocks["refresh_schematic"].assert_not_called()
        return r

    def test_schematic_stops_before_pcb(self):
        r = self.execute("schematic")
        self.assertTrue(r["ok"], r)
        self.mocks["refresh_schematic"].assert_called_once()
        self.assertEqual(set(self.calls), {"find_board", "resolve_parts", "symbol_geometry"})
        self.mocks["run_pcb"].assert_not_called()

    def test_layout_stops_before_routing(self):
        self.pcb.update(pads={}, outline=None)
        r = self.execute("layout")
        self.assertTrue(r["ok"], r)
        self.assertIn("pcb_import", self.calls)
        self.assertNotIn("pcb_clear", self.calls)
        self.assertTrue(self.calls["pcb_stackup"]["configure"])
        self.assertIs(self.mocks["run_pcb"].call_args.args[6], False)

    def test_existing_layout_retained_without_relayout(self):
        r = self.execute("layout")
        self.assertFalse(r["ok"])
        self.assertNotIn("pcb_import", self.calls)
        self.assertNotIn("pcb_clear", self.calls)

    def test_route_reports_stale_board_before_writing(self):
        comp = next(iter(self.pcb["pads"].values()))
        comp["pads"][0]["net"] = "WRONG"
        comp["lcsc"] = "C0"
        r = self.execute("route")
        self.assertFalse(r["ok"])
        self.assertIn("WRONG", r["error"])
        self.assertNotIn("pcb_repour", self.calls)
        self.assertNotIn("pcb_import", self.calls)

    def test_first_route_on_layout_keeps_placement_and_creates_ground(self):
        self.pcb["previousPours"] = [dict(id="old",net="3V3",layer=2)]
        via = {"x": 17, "y": 20, "fromX": 16, "fromY": 21}
        self.mocks["plan_routing"].return_value = {
            "style": "chamfer45", "netProps": {}, "widthClasses": [], "groundNet": "GND",
            "groundVias": {"vias": [via]}, "pours": {"pours": []}, "differentialPairs": [],
            "engine": {}, "fallbackEngine": None, "layerStack": {},
            "direct": {"stats": {"direct": 0, "straight": 0}, "tracks": [], "left": []}}
        self.mocks["run_fp_slots"].return_value = []
        with patch.object(pipeline, "route_summary", return_value=""), \
                patch.object(pipeline, "render_routing_md", return_value=""):
            r = self.execute("route")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["previousPours"],self.pcb["previousPours"])
        self.assertEqual(r["pours"],self.responses["pcb_route"]["fills"])
        self.assertTrue(self.mocks["plan_routing"].call_args.kwargs["make_ground"])
        self.assertEqual(self.calls["pcb_route"]["vias"], [{"x": 27, "y": 40, "fromX": 26, "fromY": 41}])
        self.assertFalse(set(self.calls) & {"pcb_apply", "pcb_import", "pcb_clear", "pcb_silk"})
        self.mocks["run_stitch"].assert_called_once()
        self.mocks["run_differential_check"].assert_called_once()

    def test_cli_rejects_conflicting_actions(self):
        for options in (["route", "--relayout"], ["route", "--no-route"], ["layout", "--target", "new-board"],
                        ["schematic", "--relayout"]):
            with self.subTest(options=options), patch("easyboard.cli.EdaCli.find") as find:
                self.assertEqual(main(["build", str(SPEC), "--decide", "agent", "--stage", *options]), 2)
                find.assert_not_called()

    def test_cli_reuses_board_for_each_single_stage(self):
        for stage in ("layout", "route", "schematic"):
            with self.subTest(stage=stage), patch("easyboard.cli.EdaCli.find"), \
                    patch.object(pipeline, "modify", return_value={"ok": True, "runDir": "."}) as modify, \
                    patch("easyboard.digest.digest", return_value=""):
                self.assertEqual(main(["build", str(SPEC), "--decide", "agent", "--stage", stage]), 0)
                self.assertEqual(modify.call_args.kwargs["stage"], stage)
                self.assertEqual(modify.call_args.kwargs["route"], stage == "route")

    def test_release_distinguishes_layout_read_only_and_route(self):
        for name, stage, step, source, ok in (
            ("01", "board", "pcb_route", "01", True), ("02", "schematic", "sch_refresh", "01", True),
            ("03", "layout", "pcb_apply", "03", False), ("04", "route", "pcb_pads", "03", False),
            ("05", "route", "pcb_reroute", "05", True)):
            folder = self.root / name
            folder.mkdir()
            (folder / "report.json").write_text(json.dumps({"stage": stage, "ids": {"pcbUuid": "pcb"},
                "steps": [{"name": step}], "ok": True, "specSha256": self.spec.fingerprint}))
            info, items = provenance(self.root / "export", {}, "pcb", "board", self.spec.fingerprint)
            self.assertEqual(Path(info["buildRun"]).name, source)
            self.assertEqual(info["buildOk"], ok)
            self.assertEqual(any(i["code"] == "R93" for i in items), not ok)


    def test_oversized_block_creates_no_empty_project_or_board(self):
        self.spec.name = "oversize"
        self.cli.executable = "lceda"
        self.cli.version.return_value = "4.1.126"
        self.cli.doctor.return_value = {}
        self.cli.run.return_value = {"mode": "HALF_OFFLINE"}
        self.session.id = "session"
        with patch.object(pipeline, "plan_drawing", side_effect=ValueError("A4 功能块过大")):
            r = pipeline.build(self.spec, self.cli, self.root / "runs", stage="schematic")
        self.assertIn("A4 功能块过大", r["error"])
        self.assertNotIn("create_project", self.calls)
        self.assertNotIn("add_board", self.calls)

    def test_new_schematic_checks_electrical_and_leaves_pcb_blank(self):
        self.spec.name = "new-logic"
        self.cli.executable = "lceda"
        self.cli.version.return_value = "4.1.126"
        self.cli.doctor.return_value = {}
        self.cli.run.return_value = {"mode": "HALF_OFFLINE"}
        self.session.id = "session"
        for name, p in self.responses["resolve_parts"].items():
            p.update(libraryUuid=name, name=name)
        stat = {"total": 1, "failed": []}
        self.responses.update(prepare_pages={"pages": [{"name": "p1", "uuid": "page"}]}, create_project=self.responses["find_board"],
            place_parts={"placed": [{"ref": p.ref, "primitiveId": p.ref} for p in self.spec.parts],
                         "persisted": {"ok": True}}, draw_zones={"zones": []},
            draw_items={"wires": stat, "flags": stat, "persisted": {"ok": True}})
        with patch.object(pipeline, "project_tree", return_value={"boards": 1, "boardNames": [self.spec.board_name]}):
            r = pipeline.build(self.spec, self.cli, self.root / "runs", stage="schematic")
        self.assertTrue(r["ok"], r.get("error"))
        self.assertEqual(self.calls["prepare_pages"]["names"][0], r["ids"]["pageName"])
        self.assertTrue(r["netlist"]["ok"])
        self.mocks["run_sim"].assert_called_once()
        self.mocks["run_release"].assert_not_called()
        self.mocks["run_pcb"].assert_not_called()
        self.assertNotIn("pcb_stackup", self.calls)

    def test_gpio_keeps_compound_function_and_polarity(self):
        from easyboard.verify.pins import pin_name_matches
        symbol = "PC13-TAMPER-RTC"
        self.assertTrue(pin_name_matches(symbol, "PC13"))
        self.assertTrue(pin_name_matches(symbol, "TAMPER-RTC"))
        self.assertFalse(pin_name_matches(symbol, "PC13-TAMPER"))
        self.assertFalse(pin_name_matches(symbol, "PC14"))
        self.assertFalse(pin_name_matches("D-", "D+"))

    def test_trace_span_uses_absolute_pads_on_reroute(self):
        from easyboard.skills.easyboard.scripts.trace_span import run_readback, measure
        steps = self.root / "steps"
        steps.mkdir()
        pads = [{"num": num, "shape": "RECT", "net": "wire", "x": x, "y": -90,
                 "rot": 0, "w": 10, "h": 10, "layer": 1, "tht": False} for num, x in [("1", 230), ("2", 330)]]
        lines = [{"net": "wire", "layer": 1, "x0": 230, "y0": -90, "x1": 330, "y1": -90, "width": 5}]
        data = {"pcb_stackup": {"copper": [1, 2]}, "pcb_pads": {"pads": {"U1": {"pads": pads}}},
                "pcb_repour": {"fills": [{"net": "GND", "layer": 1}]},
                "pcb_reroute": {"routed": {"lines": lines, "arcs": [], "vias": []}}}
        for i, (step, output) in enumerate(data.items()):
            (steps / f"{i}_{step}.json").write_text(json.dumps({"output": output}))
        pcb = run_readback(self.root)
        self.assertAlmostEqual(measure(pcb, "wire", "U1.1", "U1.2")["landEdgeToEdgeMm"], 2.286)
        self.assertEqual(pcb["fills"], data["pcb_repour"]["fills"])
        (steps / "5_pcb_route.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "唯一"):
            run_readback(self.root)
