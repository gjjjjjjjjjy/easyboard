"""Optional geometry diagnostic used by the PCB reviewer."""
import importlib.util
from pathlib import Path
import unittest


@unittest.skipUnless(all(importlib.util.find_spec(n) for n in ("gerbonara", "shapely")), "optional CAM dependencies")
class ReturnPath(unittest.TestCase):
    def test_quarter_turn_with_zero_inside_radius(self):
        from math import pi
        from gerbonara.graphic_primitives import Arc
        from shapely.geometry import Point
        from easyboard.skills.easyboard.scripts.return_path import primitive

        for arc in (Arc(1, 0, 0, 1, 0, 0, False, 2), Arc(0, 1, 1, 0, 0, 0, True, 2)):
            copper = primitive(arc)
            self.assertAlmostEqual(copper.area, 2 * pi, delta=.002)
            self.assertTrue(copper.contains(Point(1.3, 1.3)))
            self.assertFalse(copper.contains(Point(-.1, -.1)))

    def test_vss_cut_distinguishes_a_second_plated_return(self):
        from shapely.geometry import Point, box

        path = Path(__file__).resolve().parents[1] / "easyboard/skills/easyboard/scripts/return_path.py"
        spec = importlib.util.spec_from_file_location("return_path", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        land = box(0, 0, 1, 1)
        top = land.union(box(.2, .45, 4, .55)).union(box(3.8, 0, 7, 1))
        images = {"GTL": top, "G1": land}
        via = Point(.5, .5).buffer(.1).boundary
        probes = [("G1", .4, .4), ("GTL", 3.87, .5), ("GTL", 6, .4)]
        self.assertEqual(len(set(module.components(images, [via], probes))), 1)
        images["GTL"] = top.difference(box(3.7, .4, 3.9, .6))
        witnesses = [probes[0], probes[2]]
        self.assertEqual(len(set(module.components(images, [via], witnesses))), 2)
        images["G1"] = box(0, 0, 7, 1)
        via2 = Point(6, .5).buffer(.1).boundary
        self.assertEqual(len(set(module.components(images, [via, via2], witnesses))), 1)
        path = module.copper_witness(images,[via,via2],*witnesses)
        self.assertEqual(path["crossings"],[{"fromLayer":"G1","toLayer":"GTL","holeCenterMm":[6,.5]}])
        self.assertFalse(path["sameCopperPiece"])
        self.assertFalse(module.copper_witness(images,[via],*witnesses)["connected"])
        self.assertTrue(module.copper_witness(images,[via,via2],witnesses[0],witnesses[0])["sameCopperPiece"])


    def test_actual_clear_polarity_and_drill_barrel(self):
        from io import BytesIO
        from zipfile import ZipFile
        from shapely.geometry import Point

        path = Path(__file__).resolve().parents[1] / "easyboard/skills/easyboard/scripts/return_path.py"
        spec = importlib.util.spec_from_file_location("return_path", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        gerber = ("%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,2.000*%\n%ADD11C,0.450*%\n"
                  "%LPD*%\nD10*\nX5000000Y5000000D03*\n%LPC*%\nD11*\nX5600000Y5000000D03*\nM02*")
        drill = "M48\nMETRIC,TZ\nT01C0.300\n%\nT01\nX5.000Y5.000\nM30"
        with ZipFile(BytesIO(), "w") as z:
            for layer in module.LAYERS:
                z.writestr("copper." + layer, gerber)
            z.writestr("Drill_PTH_Through.DRL", drill)
            surfaces, barrels = module.read_artwork(z)
            self.assertEqual(len(barrels), 1)
            self.assertFalse(surfaces["G1"].covers(Point(5, 5)))
            self.assertFalse(surfaces["G1"].covers(Point(5.6, 5)))
            roots = module.components(surfaces, barrels, [("G1", 4.5, 5), ("GBL", 4.5, 5)])
            self.assertEqual(roots[0], roots[1])
            z.writestr("Drill_PTH_Through_Via.DRL", drill)
            _, checked = module.read_artwork(z)
            self.assertEqual(len(checked), 1)
            z.writestr("copper.G4", gerber)
            with self.assertRaisesRegex(ValueError, "连续编号"):
                module.read_artwork(z)
            z.writestr("copper.G3", gerber)
            surfaces, barrels = module.read_artwork(z)
            self.assertEqual(list(surfaces), ["GTL", "G1", "G2", "G3", "G4", "GBL"])
            z.writestr("old/Drill_PTH_Through.DRL", drill)
            with self.assertRaisesRegex(ValueError, "重名"):
                module.read_artwork(z)

        with ZipFile(BytesIO(), "w") as z:
            for layer in module.LAYERS:
                z.writestr("copper." + layer, gerber)
            z.writestr("Drill_PTH_Through.DRL", drill)
            z.writestr("Drill_PTH_Through_Via.DRL", drill.replace("C0.300", "C0.200"))
            with self.assertRaisesRegex(ValueError, "孔径不符"):
                module.read_artwork(z)
