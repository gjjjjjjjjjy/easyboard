"""从公开输入验证层序、封装来源、局部铜和直流负载覆盖，使用小型合成电路。"""
import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from easyboard.design.critical import critical_paths, inspect_copper, usb_spans
from easyboard.design.pcb_place import MIL, check_pcb, filter_summary, pads_from_plan, plan_pcb
from easyboard.design.power import power_needs
from easyboard.design.physical_zones import inspect_zones, zone_summary
from easyboard.design.route_plan import load_footprints, spec_footprints
from easyboard.design.spec import DesignSpec, SpecError
from easyboard.iteration import handoff, render_handoff
from easyboard.review import review_context, recheck_copper
from easyboard.sim import build_model, coverage_summary

ROOT = Path(__file__).resolve().parents[1]


def circuit():
    return {"project": {"name": "probe"}, "board": {"widthMm": 20, "heightMm": 20},
            "parts": [{"ref": "J1", "lcsc": "C1"}, {"ref": "J2", "lcsc": "C2"}],
            "nets": {"5V": ["J1.1", "J2.1"]}, "netProps": {"5V": {"kind": "power"}}}


class GeometrySource(unittest.TestCase):
    def test_stale_pin_names(self):
        with self.assertRaisesRegex(SpecError, "pinNames.U9"):
            DesignSpec.from_dict(dict(circuit(), pinNames={"U9": {"1": "IN"}}))

    def test_same_designator_and_pad_after_change(self):
        src = circuit()
        target = DesignSpec.from_dict(circuit())
        target.parts[0].lcsc = "C200"
        fp = {p["ref"]: {"pads": [{"num": "1", "net": "5V"}]} for p in src["parts"]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "steps").mkdir()
            step = root / "steps/08_pcb_prepare.json"
            step.write_text(json.dumps({"name": "pcb_prepare", "output": {"footprints": fp, "rotation": "cw"}}))
            (root / "spec.json").write_text(json.dumps(src))
            fps, _ = load_footprints(step)
            with self.assertRaisesRegex(SpecError, "J1.*C1.*C200"):
                spec_footprints(target, fps)
            self.assertEqual(set(spec_footprints(DesignSpec.from_dict(src), fps)), {"J1", "J2"})

    def test_readback_disagrees_with_source(self):
        fp = {r: {"pads": [{"num": "1", "net": "5V"}]} for r in ("J1", "J2")}
        fp["J2"].update(lcsc="C300", sourceLcsc="C2")
        with self.assertRaisesRegex(SpecError, "J2.*C300.*C2"):
            spec_footprints(DesignSpec.from_dict(circuit()), fp)


class CopperEvidence(unittest.TestCase):
    def setUp(self):
        self.pads = {r+".1": dict(net="$local", x=x, y=100, w=20, h=20, rot=0)
                     for r, x in (("J1", 100), ("J2", 160))}
        self.pcb = dict(fills=[], copper=[1, 2], regions=[], lines=[], vias=[], arcNets=[])

    def window(self, layers, level, purpose="quiet"):
        raw = circuit()
        raw["board"]["layers"] = layers
        win = dict(name="clear", purpose=purpose, layer=level, pins=["J1.1"], marginMm=0, reason="module")
        raw["pcb"] = {"routing": {"reviewWindows": [win]}}
        return DesignSpec.from_dict(raw)

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_layer_enumeration_and_via_edge(self):
        for n in (2, 4, 6, 8):
            self.pcb["copper"] = [1, 2, *range(15, 13+n)]
            self.pcb["vias"] = [dict(net="Near", x=113, y=100, d=8), dict(net="Far", x=120, y=100, d=8)]
            self.pcb["lines"] = [dict(layer=lid, net=f"net{lid}", x0=85, y0=100, x1=115, y1=100, width=4)
                                 for lid in self.pcb["copper"]]
            for level, layer in enumerate([1, *range(15, 13+n), 2], 1):
                with self.subTest(layers=n, level=level):
                    obs = inspect_zones(self.window(n, level), self.pcb, self.pads, [])
                    win, = obs["windows"]
                    self.assertEqual(win["layer"], layer)
                    self.assertEqual(win["tracks"], [f"net{layer}"])
                    self.assertEqual(win["vias"], ["Near"])
                    self.assertTrue(win["needsReview"])

    def test_missing_or_duplicate_layer_is_unmeasured(self):
        for ids in ([1, 2, 15], [1, 2, 15, 15], [1, 2, 15, 17]):
            self.pcb["copper"] = ids
            pending = []
            z = inspect_zones(self.window(4, 3), self.pcb, self.pads, pending)
            self.assertEqual(z["windows"], [])
            self.assertTrue(pending)

    def test_ground_does_not_count_as_power(self):
        spec = DesignSpec.from_dict(circuit())
        self.pcb["fills"] = [dict(net="GND", layer=2, polygon=[[0, 0, "L", 20, 0, 20, 20, 0, 20]])]
        z = inspect_zones(spec, self.pcb, self.pads, [], power_nets=["5V"])
        self.assertEqual(z["observedPower"]["5V"]["layers"], [])
        self.assertEqual(z["power"], [])
        self.pcb["fills"][0].update(net="$local", layer=1)
        spec.net_props["5V"]["pourAnchors"] = ["J1.1", "J2.1"]
        z = inspect_zones(spec, self.pcb, self.pads, [], power_nets=["5V"])
        self.assertEqual(z["observedPower"]["5V"]["layers"], [1])
        self.assertEqual(z["power"][0]["shared"], [0])
        del self.pads["J2.1"]
        z = inspect_zones(spec, self.pcb, self.pads, [], power_nets=["5V"])
        self.assertEqual((z["requestedGroups"], z["power"], z["unmappedPower"]), (1, [], ["5V"]))

    @unittest.skipUnless(find_spec("shapely"), "CAM 依赖")
    def test_unreadable_positive_area_unknown(self):
        self.pcb["regions"] = [dict(id="area", layer=1, rules=[7], path=[0,0,"L",200,0,200,200,0,200])]
        self.pcb["fills"] = [dict(net="GND", layer=1, polygon=[[0,0,"L",5,5]])]
        w, = inspect_zones(self.window(2, 1, "noPour"), self.pcb, self.pads, [])["windows"]
        self.assertTrue(w["maskCovered"])
        self.assertIsNone(w["pourMm2"])
        self.assertTrue(w["needsReview"])


class TrackAndThermalEvidence(unittest.TestCase):
    def test_signal_class_on_return_is_reviewed_without_changing_the_design(self):
        raw = circuit()
        raw["parts"].extend([{"ref":"U4","lcsc":"C2"},{"ref":"FB1","lcsc":"C3"}])
        raw["nets"].update({"RET":["U4.1","J1.2"], "GND_A":["J1.3","FB1.1"],
                            "GND":["FB1.2","J2.2"], "GND_OK":["J2.3","U4.2"]})
        raw["pinNames"] = {"U4":{"1":"VSSA", "2":"GPIO"}}
        raw["netProps"].update({"GND_A":{"kind":"signal"}, "GND_OK":{"kind":"signal"}})
        spec = DesignSpec.from_dict(raw)
        returns = critical_paths(spec)["returnCandidates"]
        self.assertEqual(set(returns), {"RET","GND_A"})
        self.assertEqual(returns["GND_A"]["links"], ["FB1"])
        self.assertEqual(returns["RET"]["pins"], ["U4.1"])
        self.assertEqual(spec.net_props["GND_A"]["kind"], "signal")

    def test_fixed_filter_cap_measured_from_readback_with_pin_hint(self):
        spec = DesignSpec.load(ROOT/"examples/stm32-ldo/spec.json")
        fps, direction = load_footprints(ROOT/"tests/fixtures/stm32-ldo.footprints.json")
        spec.board_auto = False
        spec.pcb_placement["C6"] = {"atMm":[3, 3], "near":"U2.2"}
        size = (48*MIL, 38*MIL)
        plan = plan_pcb(spec, fps, size, direction)
        self.assertEqual(plan["filterOwners"]["C6"], "U2")
        pads = pads_from_plan(fps, plan)
        positions = {ref+"."+p["num"]: p for ref,part in pads.items() for p in part["pads"]}
        point = positions["U2.2"]
        positions["C6.1"].update(x=point["x"] - 14*MIL, y=point["y"])
        spans = check_pcb(pads, size, spec, plan)["filterSpans"]
        self.assertEqual(spans[0], dict(cap="C6.1", target="U2.2", centerMm=14, net="3V3"))
        self.assertIn("C6.1→U2.2", filter_summary(spans))
        self.assertIn("C5.1", [row["cap"] for row in spans])

    def test_unclassified_signal_neck_and_arc(self):
        data = circuit()
        data["board"]["layers"] = 6
        pcb = dict(pads={}, outline=[], copper=[1,15,16,17,18,2], lines=[
            dict(net="SENSE", width=3.504, layer=17, x0=0, y0=0, x1=20, y1=0),
            dict(net="RESET", width=8, layer=1, x0=10, y0=10, x1=50, y1=10),
            dict(net="RESET", width=8, layer=1, x0=50, y0=10, x1=50, y1=50)],
            vias=[], arcNets=["AUX"], regions=[], fills=[])
        audit = inspect_copper(DesignSpec.from_dict(data), pcb)
        self.assertEqual(audit["trackWidths"]["below"], [0])
        self.assertEqual(audit["trackWidths"]["arcNets"], ["AUX"])
        self.assertEqual(audit["traceReview"]["rightAngles"][0]["net"], "RESET")
        self.assertTrue(any("串联直角 1" in row for row in audit["pending"]))
        self.assertTrue(any("SENSE" in s and "0.0890" in s for s in audit["pending"]))
        data["board"]["layers"] = 2
        pcb.update(copper=[1,2], lines=[dict(net="D", width=4.5, layer=1, x0=0, y0=0, x1=12, y1=0)])
        self.assertEqual(inspect_copper(DesignSpec.from_dict(data), pcb)["trackWidths"]["below"], [0])

    def test_native_package_drives_thermal_estimate(self):
        spec = DesignSpec.load(ROOT/"examples/stm32-ldo/spec.json")
        for fp in ("SOT-23-3_L3.0", {"name": "SOT-23-3_L3.0"}):
            pads = pads_from_plan({"U2":{"pads":[], "footprint":fp}},
                                  {"placements":[dict(ref="U2", x=0, y=0, rotation=0)]})
            rec, = power_needs(spec, {}, pads)["thermal"]
            self.assertEqual(rec["package"], "SOT-23-3_L3.0")
            self.assertEqual(rec["thetaEstimate"], 250)
            self.assertFalse(rec["pour"])

    def test_unknown_package_has_no_fictitious_temperature_or_tab(self):
        spec = DesignSpec.load(ROOT/"examples/stm32-ldo/spec.json")
        result = power_needs(spec, {}, {"U2":{"footprintName":"DFN-6","pads":[]}})
        rec, = result["thermal"]
        self.assertIn("thermalReview", rec)
        self.assertNotIn("tjMinimalPad", rec)
        self.assertEqual(result["needs"], [])


class UsbFeedthrough(unittest.TestCase):
    def setUp(self):
        self.signs = {"DP_C": "+", "DN_C": "-", "DP": "+", "DN": "-", "DP_R": "+"}
        self.pins = {"J1": {"A6": "DP_C", "B6": "DP_C", "A7": "DN_C", "B7": "DN_C"},
                     "U2": {"1": "DP_C", "6": "DP", "4": "DN_C", "3": "DN", "2": "GND", "5": "VBUS"},
                     "U1": {"8": "DP", "9": "DN"}}
        self.pending = []

    def spans(self, esd="U2"):
        pads = {ref: dict(pads=[dict(num=k, net=v) for k,v in pins.items()]) for ref,pins in self.pins.items()}
        pads[esd]["lcsc"] = "C7519"

        def measure(pcb, net, start, end):
            lengths = {"DP_C": 4, "DN_C": 3, "DP": 6, "DN": 4, "DP_R": 1}
            return {"net": net, "from": start, "to": end, "landEdgeToEdgeMm": lengths[net],
                    "throughViasOnPath": 0}
        return usb_spans(self.signs, {"pads": pads}, measure, self.pending)

    def test_both_faces_continue_to_receiver(self):
        rows = self.spans()
        self.assertEqual([(r["face"], r["candidate"], r["planarSkewMm"]) for r in rows],
                         [("A", "U1", 3), ("B", "U1", 3)])
        self.assertEqual([leg["from"] for leg in rows[1]["dm"]], ["J1.B7", "U2.3"])
        self.assertEqual(self.pending, [])

    def test_diode_reference_then_resistor(self):
        self.pins["D1"] = self.pins.pop("U2")
        self.pins["R1"] = {"1": "DP", "2": "DP_R"}
        self.pins["U1"]["8"] = "DP_R"
        self.assertEqual([r["planarSkewMm"] for r in self.spans("D1")], [4, 4])

    def test_same_net_parallel_tap(self):
        self.pins["U2"].update({"6": "DP_C", "3": "DN_C"})
        self.pins["U1"] = {"8": "DP_C", "9": "DN_C"}
        self.assertEqual([(r["candidate"], len(r["dp"])) for r in self.spans()], [("U1", 1), ("U1", 1)])
        self.assertEqual(self.pending, [])

    def test_missing_and_crossed_outputs(self):
        self.pins["U2"].update({"6": "", "3": "DP"})
        self.assertEqual(self.spans(), [])
        self.assertTrue(any("极性异常" in s for s in self.pending))
        self.assertTrue(any("缺可追踪" in s for s in self.pending))

    def test_worst_candidate_and_clock_visible_even_with_many_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/"sample"
            run.mkdir()
            rows = self.spans()
            rows[1]["planarSkewMm"] = 4.2
            critical = dict(usbSpans=rows, clockWindows=[dict(ref="Y4", projectedTracks=[[1,"SW"]])],
                            pending=[str(i) for i in range(10)])
            report = dict(ids={"pcbUuid":"single"}, critical=critical, ok=True, steps=[])
            (run/"report.json").write_text(json.dumps(report))
            brief = render_handoff(handoff(review_context(None, run, None, [])))
            self.assertIn("4.2 mm J1.B→U1", brief)
            self.assertIn("Y4 其他层/网 1 组", brief)


class LoadEvidence(unittest.TestCase):
    def setUp(self):
        self.spec = DesignSpec.load(ROOT/"examples/stm32-ldo/spec.json")
        self.parts = json.loads((ROOT/"tests/fixtures/stm32-ldo.parts.json").read_text())
        self.params = self.parts[next(p.lcsc for p in self.spec.parts if p.ref == "U1")]["params"]
        self.params.pop("Current - Supply", None)
        self.rail = self.spec.net_props["3V3"]
        self.rail.update(typicalMa=80, currentMa=200, externalLoadMa=20)

    def coverage(self):
        return build_model(self.spec, self.parts)["meta"]["loadCoverage"]["3V3"]

    def test_differentiate_estimated_missing_and_specified(self):
        self.assertIn("U1", self.coverage()["estimated"])
        self.rail["externalLoadMa"] = 100
        self.assertIn("U1", self.coverage()["omitted"])
        self.params["Current - Supply"] = "25mA"
        self.assertIn("U1", self.coverage()["specified"])
        self.assertNotIn("estimated", self.coverage())

    def test_unknown_and_external_grouped_separately(self):
        del self.rail["externalLoadMa"]
        combined = self.coverage()
        self.assertIn("U1", combined["pooled"])
        self.assertIn("H1", combined["sharedPorts"])
        self.assertNotIn("estimated", combined)
        self.params["Current - Supply"] = "0.2mA"
        self.assertIn("H1", self.coverage()["unspecifiedPorts"])

    def test_fractional_budget_is_not_rounded_to_zero(self):
        self.rail.update(typicalMa=20.125)
        model = build_model(self.spec, self.parts)
        self.assertIn("IU1_3v3 3v3 0 DC 0.000125", model["netlist"])
        self.assertTrue(any("0.125 mA" in a for a in model["assumptions"]))

    def test_compact_review_preserves_unverified_coverage(self):
        loads = {"3V3": self.coverage()}
        z = inspect_zones(DesignSpec.from_dict(circuit()), {"fills":[]}, {}, [], power_nets=["5V"])
        report = dict(ids={"pcbUuid":"single"}, ok=True, steps=[], simulation={"ok":True,"loadCoverage":loads},
                      critical=dict(zones=z, pending=[]))
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / "one"
            run.mkdir()
            (run/"report.json").write_text(json.dumps(report))
            data = handoff(review_context(None, run, None, []))
            self.assertEqual(data["coverage"]["负载"], coverage_summary(loads))
            self.assertIn(zone_summary(z), render_handoff(data))
            self.assertIn("U1", loads["3V3"]["estimated"])


class Replay(unittest.TestCase):
    def test_recheck_source_and_preserve_report(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            raw = circuit()
            (p/"spec.json").write_text(json.dumps(raw))
            report = {"specSha256": DesignSpec.from_dict(raw).fingerprint}
            (p/"report.json").write_text(json.dumps(report))
            pcb = dict(copper=[1,2], fills=[], pads={}, lines=[], vias=[], arcNets=[], bodies={})
            (p/"critical-copper.json").write_text(json.dumps(pcb))
            obs = recheck_copper(p)
            self.assertEqual(obs["zones"]["unmappedPower"], ["5V"])
            self.assertEqual(json.loads((p/"report.json").read_text()), report)
            raw["parts"][0]["lcsc"] = "C120"
            (p/"spec.json").write_text(json.dumps(raw))
            with self.assertRaises(ValueError):
                recheck_copper(p)

    def test_reroute_drc_survives_interruption_until_measured(self):
        with tempfile.TemporaryDirectory() as directory:
            def step(index, action, success, measured):
                run = Path(directory)/index
                run.mkdir()
                report = dict(ids={"pcbUuid":"same"}, ok=success, steps=[dict(name=action, ok=success)])
                if measured:
                    report["pcbDrc"] = {"byCategory":{} if success else {"Connection Error": 2}}
                    (run/"steps").mkdir()
                    (run/"steps"/f"02_{action}.json").write_text(json.dumps({"output":{"drc":[]}}))
                (run/"report.json").write_text(json.dumps(report))
                return handoff(review_context(None, run, None, []))
            step("01", "pcb_route", False, True)
            fresh = step("02", "pcb_reroute", False, True)
            self.assertEqual(fresh["coverage"]["DRC"], "2")
            self.assertEqual([s["key"] for s in fresh["issues"]], ["pcb_reroute"])
            self.assertIn("×2", fresh["issues"][0]["kind"])
            interrupted = step("03", "plan_routing", False, False)
            self.assertIn("pcb_reroute", [s["key"] for s in interrupted["issues"]])
            self.assertEqual(step("04", "pcb_route", True, True)["issues"], [])

    def test_stitch_exposes_final_drc_and_skipped_ground_contacts(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/"native"
            (run/"steps").mkdir(parents=True)
            report = dict(ids={"pcbUuid":"same"}, ok=False, steps=[dict(name="pcb_stitch", ok=False)])
            (run/"report.json").write_text(json.dumps(report))
            (run/"routing_plan.json").write_text(json.dumps({"groundVias":{"skipped":["U3.2"]}}))
            (run/"steps/01_pcb_stitch.json").write_text(json.dumps(
                {"output":{"drc":{"violations":[{"object1":"(GND): C4_2"}]}}}))
            brief = render_handoff(handoff(review_context(None, run, None, [])))
            self.assertIn("C4_2", brief)
            self.assertIn("未打地孔 U3.2", brief)

    def test_route_error_in_brief_instead_of_truncated_network_list(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/"sample"
            (run/"steps").mkdir(parents=True)
            old = Path(directory)/"earlier"
            old.mkdir()
            (old/"report.json").write_text(json.dumps(dict(ids={"pcbUuid":"single"}, ok=True, steps=[])))
            (old/"findings.json").write_text(json.dumps(dict(pcbUuid="single", items={
                f"old-{i}":{"issue": str(i)} for i in range(8)})))
            report = dict(ids={"pcbUuid":"single"}, ok=False, steps=[
                dict(name="pcb_route", ok=False, summary="net " * 200)])
            (run/"report.json").write_text(json.dumps(report))
            issue = dict(errorType="Connection Error", net="SCL", obj1=dict(typeName="SMD Pad", suffix="(SCL): U4_2"))
            (run/"steps/08_pcb_route.json").write_text(json.dumps(dict(output=dict(
                drc=[dict(name="Connection Error", list=[issue])]))))
            data = handoff(review_context(None, run, None, []))
            self.assertIn("U4_2", data["issues"][0]["issue"])
            self.assertIn("SCL", data["issues"][0]["issue"])
            self.assertEqual(data["total"], 9)
