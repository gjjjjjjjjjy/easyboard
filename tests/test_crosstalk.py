"""Readback and optional ngspice checks. No editor, API or board-specific data."""

from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from easyboard.cli import main
from easyboard.design.crosstalk import assess, live_review, native
from easyboard.sim import find_ngspice


def trace(net, layer, y, x0=0, x1=120):
    return dict(net=net, layer=layer, x0=x0, y0=y, x1=x1, y1=y, width=5.0)


def board(offset=0):
    layers = [1, 15, 16, 17, 18, 2]
    stack = []
    for index, layer in enumerate(layers):
        if index:
            stack.append(
                dict(kind="dielectric", thickness=[4, 21.65, 4.33, 21.65, 4][index - 1], permittivity=4.2)
            )
        stack.append(dict(kind="copper", layerId=layer, thickness=0.6))
    return dict(
        copper=layers,
        physicalStackup=dict(unit="mil", layers=stack),
        lines=[
            trace("A+", 16, 0),
            trace("A-", 16, 12),
            trace("B+", 17, offset),
            trace("B-", 17, 12 + offset),
        ],
        fills=[
            dict(net="GND", layer=ly, fill=True, polygon=[[-3, -5, "L", 16, -5, 16, 6, -3, 6, -3, -5]])
            for ly in (15, 18)
        ],
        nativeNetworks=dict(pairs=[dict(name=s, positiveNet=s + "+", negativeNet=s + "-") for s in "AB"]),
    )


class Screen(unittest.TestCase):
    def test_homogeneous_prepregs_use_the_total_gap_without_rewriting_stack(self):
        from easyboard.design.crosstalk import stack_section
        data = board()
        expected = stack_section(data, [3, 4])
        layers = data["physicalStackup"]["layers"]
        ply = layers[5]
        layers[5:6] = [dict(ply, thickness=ply["thickness"]/2) for _ in range(2)]
        self.assertEqual(stack_section(data, [3, 4]), expected)
        self.assertEqual(len(layers), 12)
        layers[6]["permittivity"] = 3.9
        with self.assertRaisesRegex(ValueError, "多介质"):
            stack_section(data, [3, 4])

    def test_equal_trace_lengths_do_not_prove_pair_routing(self):
        d = board()
        d["nativeNetworks"]["pairs"] = d["nativeNetworks"]["pairs"][:1]
        for layer, gap, pct in ((16, 10, 100), (17, 10, 0), (16, 60, 0)):
            d["lines"] = [trace("A+", 16, 0), trace("A-", layer, gap, 120, 0)]
            row, = assess(d)["pairCoverage"]
            self.assertEqual([leg["coveragePct"] for leg in row["legs"]], [pct, pct])
        d["lines"] = [trace("A+", 16, 0), trace("A-", 16, 10, 0, 50), trace("A-", 16, 18, 25, 60)]
        self.assertEqual(assess(d)["pairCoverage"][0]["legs"][0]["coveragePct"], 50)
        d["lines"] = d["lines"][:1]
        self.assertIn("缺直段", assess(d)["summary"])

    @patch("easyboard.sim.run_ngspice")
    def test_neither_pair_itself_nor_far_or_perpendicular_traces(self, run):
        data = board(50)
        data["lines"].extend([dict(trace("CLK", 16, -10, 0, 0), y1=130), trace("near", 2, 5)])
        self.assertEqual(assess(data)["candidates"], [])
        data["lines"] = [trace("CLK", 16, 1), trace("GPIO", 16, 10)]
        data["nativeNetworks"]["pairs"] = []
        report = assess(data)
        self.assertEqual(report["candidates"][0]["layers"], [3, 3])
        self.assertIn("仅几何", report["summary"])
        data["lines"][0]["net"] = "GPIO2"
        self.assertIsNone(
            live_review(SimpleNamespace(differential_pairs=[]), {"usb": {}, "fast": {}}, {}, data)
        )
        run.assert_not_called()

    def test_missing_parameters_and_segment_merging(self):
        data = board()
        data["lines"] = [
            trace(t["net"], t["layer"], t["y0"], i + 10, i) for i in range(0, 120, 10) for t in data["lines"]
        ]
        del data["physicalStackup"]["layers"][5]["permittivity"]
        with patch("easyboard.sim.find_ngspice") as find:
            report = assess(data)
            self.assertIn("介电常数", report["summary"])
            self.assertEqual(report["models"], [])
            self.assertEqual(len(report["candidates"]), 1)
            risk = report["candidates"][0]
            self.assertEqual(
                (risk["layers"], risk["parallelMm"], risk["projectedGapMil"]), ([3, 4], 3.048, -5.0)
            )
            find.assert_not_called()

    def test_shallow_divergence_counts_only_the_close_half(self):
        d = board()
        d["nativeNetworks"]["pairs"].pop()
        d["lines"] = [trace("A+", 1, 0, 0, 2000), dict(trace("A-", 1, 10, 0, 2000), y1=30)]
        self.assertEqual(assess(d)["pairCoverage"][0]["legs"][0]["coveragePct"], 50)

    def test_pair_review_survives_an_empty_neighbour_scan(self):
        d = board()
        d["nativeNetworks"]["pairs"].pop()
        d["lines"] = [trace("A+", 1, 0), trace("A-", 2, 0)]
        result = live_review(SimpleNamespace(differential_pairs=[]), {"usb": {}, "fast": {}}, {}, d)
        self.assertEqual(result["candidates"], [])
        self.assertIn("无近邻平行直段 1 对", result["summary"])

    def test_live_assignment_aliases_and_conflict(self):
        data = board()
        data["nativeNetworks"]["pairs"].pop()
        spec = SimpleNamespace(differential_pairs=[SimpleNamespace(name="B", positive="P", negative="N")])
        paths = dict(fast={}, usb={"P": {}, "N": {}})
        metrics = {"P": dict(actual="B+"), "N": dict(actual="B-")}
        with patch("easyboard.sim.find_ngspice", return_value=None):
            result = live_review(spec, paths, metrics, data)
        self.assertIn("缺 ngspice", result["summary"])
        self.assertEqual(result["candidates"][0]["groups"], ["A", "B"])
        self.assertEqual(len(data["nativeNetworks"]["pairs"]), 1)
        metrics["N"]["actual"] = "A-"
        self.assertIn("冲突", live_review(spec, paths, metrics, data)["summary"])

    def test_screen_stays_read_only_and_checks_identity(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "before.epcb2"
            rows = []

            def put(k, key, data):
                rows.append(json.dumps(dict(type=k, id=key)) + "|" * 2 + json.dumps(data) + "|")

            put("DOCHEAD", 0, dict(docType="PCB", uuid="uid"))
            put("LAYER", 1, dict(layerId=1, layerType="TOP", use=True))
            put("LAYER", 2, dict(layerId=2, layerType="BOTTOM", use=True))
            for i, name in enumerate(["P", "N", "CLK"]):
                if i < 2:
                    put("NET", json.dumps(["NET", name]), dict(differentialName="A", isPositiveNet=i == 0))
                put(
                    "LINE",
                    i,
                    dict(netName=name, layerId=1, width=4, startX=0, endX=100, startY=10 * i, endY=10 * i),
                )
            text = "\n".join(rows)
            path.write_text(text)
            pcb = native(path)
            self.assertEqual(assess(pcb)["candidates"][0]["nets"], ["N", "CLK"])
            with self.assertRaisesRegex(ValueError, "UUID"):
                assess(pcb, dict(pcb, pcbUuid="another"))
            with redirect_stdout(StringIO()) as output:
                main(["review", str(path), "--recheck-copper", "--brief", "--json"])
            self.assertEqual(list(json.loads(output.getvalue())), ["summary"])
            self.assertIn("串联直角 0", json.loads(output.getvalue())["summary"])
            self.assertEqual(path.read_text(), text)
            for i, name in enumerate(["P", "N"]):
                put("LINE", i + 3, dict(netName=name, layerId=1, width=4, startX=100, endX=100,
                                        startY=10 * i, endY=30 + 10 * i))
            put("VIA", 5, dict(netName="N", centerX=100, centerY=10, viaDiameter=8))
            path.write_text("\n".join(rows))
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(["review", str(path), "--recheck-copper", "--json"]), 0)
            review = json.loads(output.getvalue())["traceReview"]
            self.assertEqual([x["net"] for x in review["rightAngles"]], ["P"])
            self.assertEqual(review["vias"], {"N": 1})

    def test_saved_board_excludes_pad_corners_after_mirroring_and_rotation(self):
        from zipfile import ZipFile
        from easyboard.design.route_shape import trace_review
        rows = []
        def add(kind, record_id, **body):
            rows.append(json.dumps(dict(type=kind, id=record_id)) + "|" * 2 + json.dumps(body) + "|")
        add("DOCHEAD", 0, docType="FOOTPRINT", uuid="fp")
        add("CANVAS", 1, originX=100, originY=200)
        add("PAD", "land", centerX=103, centerY=208, padAngle=90, layerId=1,
            defaultPad={"padType":"RECT", "width":8, "height":4})
        add("DOCHEAD", 0, docType="PCB", uuid="board")
        add("LAYER", 2, layerId=2, layerType="BOTTOM", use=True)
        add("COMPONENT", "c", x=50, y=40, layerId=2, angle=90)
        add("ATTR", 1, parentId="c", key="Footprint", value="fp")
        add("PAD_NET", json.dumps(["PAD_NET","c","1","land"]), padNet="A")
        add("LINE", 1, layerId=2, netName="A", startX=20, startY=43, endX=58, endY=43, width=3)
        add("LINE", 2, layerId=2, netName="A", startX=58, startY=43, endX=58, endY=70, width=3)
        with TemporaryDirectory() as root:
            path = Path(root) / "sample.epro2"
            with ZipFile(path, "w") as z:
                z.writestr("sample.epru", "\n".join(rows))
            board = native(path)
        self.assertEqual(board["missingLands"], 0)
        land, = board["pads"]["c"]["pads"]
        self.assertEqual((land["x"],land["y"],land["rot"],land["layer"]), (58,43,0,2))
        self.assertEqual(len(trace_review(board, {})["rightAngles"]), 1)
        self.assertEqual(trace_review(board, board["pads"])["rightAngles"], [])

    def test_no_ground_no_model(self):
        data = board()
        data["fills"][0]["net"] = "VCC"
        with patch("easyboard.sim.run_ngspice") as run:
            self.assertIn("参考地", assess(data)["summary"])
            run.assert_not_called()

    def test_brief_reports_rising_far_end_even_when_near_end_improves(self):
        def model(near, far):
            return dict(risePs=60, peaks=[dict(drive=["A"], quiet="B", nextMvPerV=near, fextMvPerV=far)])

        with patch("easyboard.design.crosstalk._simulate", side_effect=[model(40, 6), model(80, 1)]):
            text = assess(board(), board())["summary"]
        self.assertIn("近端 A→B 80.0→40.0", text)
        self.assertIn("远端 A→B 1.0→6.0", text)

        with patch("easyboard.design.crosstalk._simulate", side_effect=[model(12, 0.671), model(12, 0.670)]):
            text = assess(board(), board())["summary"]
        self.assertIn("远端 A→B 0.670→0.671", text)

    def test_missing_optional_package(self):
        with patch("easyboard.sim.find_ngspice", return_value="ngspice"), patch.dict(
            "sys.modules", {"easyboard.design.coupling": None}
        ):
            result = assess(board())
        self.assertIn("缺少仿真依赖", result["summary"])
        self.assertFalse(result["models"])


@unittest.skipUnless(
    all(find_spec(lib) for lib in ["scipy", "numpy", "shapely"]) and find_ngspice(), "需要 si 和 ngspice"
)
class LocalSpice(unittest.TestCase):
    def test_gap_in_ground_fill(self):
        data = board()
        data["fills"][1]["polygon"].append([0, -1, "L", 12, -1, 12, 1, 0, 1, 0, -1])
        with patch("easyboard.sim.run_ngspice") as run:
            self.assertIn("缺口", assess(data)["summary"])
            run.assert_not_called()

    def test_incomplete_run(self):
        with patch(
            "easyboard.sim.run_ngspice", return_value=dict(ok=True, values=dict(forward_end=1.0))
        ) as run:
            result = assess(board())
            self.assertFalse(result["models"])
            self.assertIn("瞬态未跑完", result["summary"])
            self.assertFalse(run.call_args.args[0].exists())

    def test_same_window_when_neighbors_swap_priority(self):
        def three_pairs(left, right):
            data = board(-left)
            data["lines"].extend([trace("C+", 17, right), trace("C-", 17, right + 12)])
            data["nativeNetworks"]["pairs"].append(dict(name="C", positiveNet="C+", negativeNet="C-"))
            return data

        result = assess(three_pairs(23, 20), three_pairs(20, 23))
        self.assertNotEqual(result["candidates"][0]["groups"], result["previous"]["candidates"][0]["groups"])
        rows = {(tuple(r["drive"]), r["quiet"]): r["nextMvPerV"] for r in result["changes"]}
        self.assertEqual(set(rows), {(("A",), "B"), (("A",), "C"), (("B", "C"), "A")})
        self.assertGreater(*rows[("A",), "B"])
        self.assertLess(*rows[("A",), "C"])

    def test_real_ngspice_reduces_coupling_after_separation(self):
        new = board(26)
        stack = new["physicalStackup"]
        stack["unit"] = "mm"
        for layer in stack["layers"]:
            layer["thickness"] *= 0.0254
        result = assess(new, board())
        self.assertFalse(result["notes"])
        self.assertEqual(len(result["changes"]), 2)
        for row in result["changes"]:
            before, after = row["nextMvPerV"]
            self.assertGreater(before, after)
            self.assertGreater(after, 0)
            self.assertEqual(len(row["fextMvPerV"]), 2)
        self.assertAlmostEqual(result["models"][0]["stackMil"][2], 4.33)
