"""过孔压焊盘核对：任何网络的过孔压在贴片焊盘上都报，散热焊盘内有意打的地过孔单独计数。"""
import unittest

from easyboard.design.via_check import lint_items, summarize, via_in_pad

MM = 1 / 0.0254


def pad(num, x, y, net, w=24, h=24, tht=False):
    return {"num": num, "x": x, "y": y, "w": w, "h": h, "rot": 0, "net": net, "tht": tht}


def via(x, y, net, d=0.6 * MM):
    return {"x": x, "y": y, "net": net, "d": d}


class ViaInPadTest(unittest.TestCase):
    def test_other_net_via_on_pad_is_reported(self):
        pads = {"R1": {"pads": [pad("1", 100, 100, "SIG"), pad("2", 140, 100, "GND")]}}
        r = via_in_pad(pads, [via(100, 100, "3V3")])
        self.assertEqual([(o["pad"], o["sameNet"]) for o in r["overlaps"]], [("R1.1", False)])

    def test_same_net_via_on_ordinary_pad_is_reported_too(self):
        # 编辑器 DRC 不报同网络的过孔压焊盘，但回流焊一样漏锡
        pads = {"R1": {"pads": [pad("1", 100, 100, "GND"), pad("2", 140, 100, "SIG")]}}
        r = via_in_pad(pads, [via(100, 100, "GND")])
        self.assertEqual([(o["pad"], o["sameNet"]) for o in r["overlaps"]], [("R1.1", True)])
        self.assertEqual(r["thermal"], [])

    def test_ring_touching_pad_counts_even_if_centre_is_outside(self):
        pads = {"R1": {"pads": [pad("1", 100, 100, "SIG"), pad("2", 300, 100, "GND")]}}   # 焊盘 1 的 x 为 88..112
        r_mil = 0.3 * MM
        self.assertTrue(via_in_pad(pads, [via(112 + r_mil - 1, 100, "GND")])["overlaps"])        # 孔环压进焊盘 1 mil
        self.assertFalse(via_in_pad(pads, [via(112 + r_mil + 1, 100, "GND")])["overlaps"])       # 离开 1 mil

    def test_through_hole_pads_are_ignored(self):
        pads = {"J1": {"pads": [pad("1", 100, 100, "GND", tht=True)]}}
        self.assertEqual(via_in_pad(pads, [via(100, 100, "GND")])["overlaps"], [])

    def test_thermal_pad_vias_counted_separately(self):
        big = pad("9", 200, 200, "GND", w=140, h=140)                         # ≈ 12.6 mm²，是其他焊盘的几十倍
        small = [pad(str(i), 120 + 20 * i, 120, "SIG", w=10, h=10) for i in range(1, 5)]
        pads = {"U1": {"pads": small + [big]}}
        r = via_in_pad(pads, [via(190, 190, "GND"), via(210, 210, "GND"), via(200, 200, "3V3")])
        self.assertEqual(len(r["thermal"]), 2)                                   # 同网络、在散热焊盘里：有意的
        self.assertEqual([o["viaNet"] for o in r["overlaps"]], ["3V3"])          # 异网络的仍然报
        msg = " ".join(i["message"] for i in lint_items(r))
        self.assertIn("DFM-03", msg)
        self.assertIn("有意打在散热焊盘内", msg)

    def test_release_guidance_distinguishes_copper_overlap_and_solderable_via_process(self):
        pads = {"D3": {"pads":[pad("1", 40, 50, "5V_OR", 79, 79)]}}
        result = via_in_pad(pads, [via(58, 25, "5V_OR")])
        msg = lint_items(result)[0]["message"]
        self.assertIn("填孔、电镀铜盖帽", msg)
        self.assertIn("异网铜重叠需改线", msg)
        self.assertIn("过孔外环", msg)

    def test_usb_connector_large_ground_land_is_an_ordinary_assembly_pad(self):
        from easyboard.design.stitching import plan_stitching
        smd = [pad(str(n),x,140,"SIG",10.2,45.3) for n,x in enumerate([130,150,170,190])]
        smd.append(pad("16",100,100,"GND",59.1,59.1))
        connector={"J1":{"pads":smd}}
        plan = plan_stitching(connector,(400,400),"GND",[],[],[])
        self.assertEqual(plan["thermal"],[])
        observed = via_in_pad(connector,[via(100,100,"GND")])
        self.assertEqual([p["pad"] for p in observed["overlaps"]],["J1.16"])
        self.assertEqual(observed["thermal"],[])

    def test_clean_board(self):
        pads = {"R1": {"pads": [pad("1", 100, 100, "SIG")]}}
        r = via_in_pad(pads, [via(200, 200, "GND")])
        self.assertEqual(r["overlaps"], [])
        self.assertIn("没有过孔压在", summarize(r))
        self.assertEqual(lint_items(r), [])

    def test_real_boards_have_none(self):
        import json
        from pathlib import Path
        d = json.loads((Path(__file__).parent / "fixtures" / "release" / "stm32-min.pads.json").read_text(encoding="utf-8"))
        r = via_in_pad(d["pads"], d["vias"])
        self.assertEqual(r["overlaps"], [])
        self.assertGreater(r["vias"], 10)


if __name__ == "__main__":
    unittest.main()
