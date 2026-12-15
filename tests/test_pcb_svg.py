"""展示页的 PCB 实物风格渲染：数据取自运行目录；原位修改时按走线端点估计板框偏移。"""
import json
import tempfile
import unittest
from pathlib import Path

from easyboard.pcb_svg import load_geometry, render_svg, write_board_svgs


def make_run(root: Path, off=(0.0, 0.0)) -> Path:
    run = root / "run"
    (run / "steps").mkdir(parents=True)
    (run / "pcb_plan.json").write_text(json.dumps({"boardMil": [400, 300]}), encoding="utf-8")
    pads = {"R1": {"x": 100, "y": 150, "rotation": 0, "pads": [
                {"num": "1", "x": 80, "y": 150, "w": 20, "h": 24, "rot": 0, "net": "5V", "layer": 1, "tht": False},
                {"num": "2", "x": 120, "y": 150, "w": 20, "h": 24, "rot": 0, "net": "GND", "layer": 1, "tht": False}]},
            "J1": {"x": 300, "y": 150, "rotation": 0, "pads": [
                {"num": "1", "x": 300, "y": 120, "w": 60, "h": 60, "rot": 0, "net": "5V", "layer": 1, "tht": True},
                {"num": "2", "x": 300, "y": 200, "w": 60, "h": 60, "rot": 0, "net": "GND", "layer": 1, "tht": True}]}}
    (run / "steps" / "20_pcb_apply.json").write_text(json.dumps({"name": "pcb_apply", "output": {"pads": pads}}), encoding="utf-8")
    ox, oy = off
    lines = [{"net": "5V", "layer": 1, "x0": 80 + ox, "y0": 150 + oy, "x1": 300 + ox, "y1": 120 + oy, "width": 20},
             {"net": "GND", "layer": 1, "x0": 120 + ox, "y0": 150 + oy, "x1": 300 + ox, "y1": 200 + oy, "width": 20},
             {"net": "5V", "layer": 2, "x0": 80 + ox, "y0": 150 + oy, "x1": 80 + ox, "y1": 60 + oy, "width": 20}]
    route = {"name": "pcb_route", "input": {"pourNet": "GND", "diameterMil": 23.6,
                                              "pours": [{"net": "GND", "layer": 1, "rect": [10 + ox, 10 + oy, 390 + ox, 290 + oy], "priority": 0}]},
             "output": {"routed": {"lines": lines, "vias": [{"net": "GND", "x": 200 + ox, "y": 250 + oy, "d": 23.6}]}}}
    (run / "steps" / "24_pcb_route.json").write_text(json.dumps(route), encoding="utf-8")
    (run / "steps" / "25_pcb_stitch.json").write_text(json.dumps({"name": "pcb_stitch", "output": {"stitch": [{"x": 50, "y": 50}]}}), encoding="utf-8")
    return run


class PcbSvgTest(unittest.TestCase):
    def test_render_top_and_bottom(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(Path(d))
            names = write_board_svgs(run, Path(d))
            self.assertEqual(names, ["board_top.svg", "board_bottom.svg", "traces_top.svg", "traces_bottom.svg"])
            top = (Path(d) / "board_top.svg").read_text(encoding="utf-8")
            bottom = (Path(d) / "board_bottom.svg").read_text(encoding="utf-8")
            self.assertTrue(top.startswith("<svg"))
            self.assertIn(">R1</text>", top)                 # 顶层有丝印位号
            self.assertNotIn("<text", bottom)                # 底层不印
            self.assertIn('mask="url(#pm1_0)"', top)         # 地覆铜按其他网络的铜挖开
            self.assertEqual(top.count('r="11.8" fill="#2a9460"'), 2)   # 走线读回的过孔 + 缝合过孔
            trace = (Path(d) / "traces_top.svg").read_text(encoding="utf-8")
            self.assertIn('<line x1="80.000" y1="150.000" x2="300.000" y2="120.000"/>', trace)
            self.assertNotIn('<line x1="80.000" y1="150.000" x2="80.000" y2="60.000"/>', trace)
            self.assertNotIn("<mask", trace)

    def test_offset_estimated_from_track_endpoints(self):
        with tempfile.TemporaryDirectory() as d:
            g = load_geometry(make_run(Path(d), off=(1000.0, 500.0)))
            self.assertEqual((g["lines"][0]["x0"], g["lines"][0]["y0"]), (80.0, 150.0))
            self.assertEqual(g["pours"][0]["rect"][:2], [10.0, 10.0])
            self.assertIn("<svg", render_svg(g, 1))

    def test_reroute_uses_readback_outline_and_board_coordinates(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(Path(d), off=(1000.0, 500.0))
            steps = run / "steps"
            pads = json.loads((steps / "20_pcb_apply.json").read_text())["output"]["pads"]
            for comp in pads.values():
                for obj in (comp, *comp["pads"]):
                    obj["x"] += 1000
                    obj["y"] += 500
            (steps / "20_pcb_apply.json").unlink()
            (run / "pcb_plan.json").unlink()
            (steps / "20_pcb_pads.json").write_text(json.dumps({"output": {"pads": pads, "outline": [1000, 500, 1400, 800]}}))
            route = json.loads((steps / "24_pcb_route.json").read_text())
            (steps / "24_pcb_route.json").unlink()
            (steps / "24_pcb_reroute.json").write_text(json.dumps({"output": route["output"]}))
            (run / "routing_plan.json").write_text(json.dumps({"pours": {"pours": route["input"]["pours"]}}))
            g = load_geometry(run)
            self.assertEqual(g["board"], [400, 300])
            self.assertEqual(g["pads"]["R1"]["pads"][0]["x"], 80)
            self.assertEqual((g["lines"][0]["x0"], g["lines"][0]["y0"]), (80, 150))
            self.assertEqual(g["pours"][0]["rect"][:2], [10, 10])

    def test_local_reroute_draws_complete_final_copper_with_cutouts_and_spokes(self):
        with tempfile.TemporaryDirectory() as d:
            run = make_run(Path(d))
            steps = run / "steps"
            (steps / "24_pcb_reroute.json").write_text(json.dumps({"input": {"mode": "local"}, "output": {"delta": {}}}))
            (steps / "20_pcb_pads.json").write_text(json.dumps({"output": {"count": 1}}))
            pads = json.loads((steps / "20_pcb_apply.json").read_text())["output"]["pads"]
            data = json.loads((steps / "24_pcb_route.json").read_text())["output"]["routed"]
            data.update(pads=pads, outline=[10, 20, 410, 320], fills=[
                {"layer": 1, "fill": True, "polygon": [[2, 3, "L", 8, 3, 8, 9, 2, 9], [3, 4, "L", 5, 4, 5, 6]]},
                {"layer": 2, "fill": False, "lineWidth": 0.65, "polygon": [[3, 4, "L", 4, 4]]},
            ])
            (run / "critical-copper.json").write_text(json.dumps(data))
            g = load_geometry(run)
            self.assertEqual(len(g["vias"]), 1)
            self.assertEqual(len(g["lines"]), len(data["lines"]))
            self.assertEqual(g["pads"]["R1"]["pads"][0]["x"], 70)
            top, bottom = render_svg(g, 1), render_svg(g, 2)
            self.assertIn('M10,10 70,10 70,70 10,70ZM20,20 40,20 40,40Z', top)
            self.assertIn('fill-rule="evenodd"', top)
            self.assertNotIn('fill-rule="evenodd"', bottom)
            self.assertIn('d="M20,20 30,20"', bottom)
            self.assertIn('stroke-width="6.5"', bottom)

    def test_missing_data_returns_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "steps").mkdir()
            self.assertIsNone(load_geometry(Path(d)))
            self.assertEqual(write_board_svgs(Path(d), Path(d)), [])


if __name__ == "__main__":
    unittest.main()
