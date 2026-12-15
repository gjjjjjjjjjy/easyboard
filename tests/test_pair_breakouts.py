"""实际焊盘夹住电源与地时，验证差分扇出、供电和回流能共存。"""
import unittest

from easyboard.design.clearance import TRACK_CLEAR
from easyboard.design.differential import pair_breakouts, route_pairs, track_segments
from easyboard.design.direct_route import plan_direct, seg_rect, pad_box
from easyboard.design.ground import VIA_DIA, plan_ground_vias, _pt_seg


def fixture(turn, shift=0):
    def rotate(x, y):
        for _ in range(turn):
            x, y = 1200 - y, x
        return x, y

    def pad(num, net, x, y, w=20.9, h=42.2):
        x, y = rotate(x, y)
        return dict(num=str(num), net=net, x=x, y=y, w=w, h=h, rot=turn*90, layer=1, tht=False)

    x, y = rotate(600, 600)
    lands = [pad(i, net, 600+dx, 600+dy)
             for i, net, dx, dy in [(1,"RXA",-37.4,-45.2),(2,"REF",0,-45.2),(3,"RXB",37.4,-45.2),
                                    (4,"TXB",37.4,45.2),(5,"AUX",shift,45.2),(6,"TXA",-37.4,45.2)]]
    pads = {"D7":dict(x=x,y=y,pads=lands),
            "F8":dict(pads=[pad(1,"AUX",696,818,46,68)])}
    pairs = []
    for ref, end, i, j in [("Z1",970,6,4),("Z2",230,1,3)]:
        p,n = lands[i-1],lands[j-1]
        a,b = pad(1,p["net"],590.65,end,12,40),pad(2,n["net"],609.35,end,12,40)
        pads[ref] = dict(pads=[a,b])
        pairs.append(dict(name=ref, positive=p["net"], negative=n["net"], pads=[[p,a],[n,b]],
                          endpoints=[[f"D7.{i}",ref+".1"],[f"D7.{j}",ref+".2"]], widthMil=6.7,
                          gapMil=12, maxSkewMm=.5, terminalLayers=("top","top"), references={1:15,2:18}))
    return pads,pairs,{"AUX":dict(kind="power",widthMil=20,currentMa=500)}


class PairContacts(unittest.TestCase):
    def test_power_branch_and_ground_via_fit_at_each_rotation(self):
        for turn in range(4):
            with self.subTest(turn=turn):
                pads,pairs,props = fixture(turn)
                marked, taps = pair_breakouts(pairs,pads,props,"REF")
                self.assertEqual(taps, {"D7.5"})
                lanes, holes = route_pairs(marked,pads,(1200,1200),[],[],[])
                self.assertEqual(holes, [])
                self.assertEqual(len(lanes),4)
                for a,b in zip(lanes[::2],lanes[1::2]):
                    self.assertAlmostEqual(a["lengthMil"],b["lengthMil"])
                lines = track_segments(lanes)
                def direct(trunk):
                    return plan_direct(pads,(1200,1200),props,"REF",existing=lines,
                                       pair_supply_pins=taps,trunk=trunk)["tracks"]
                self.assertEqual(direct([]), [])
                branch, = direct([("F8","1")])
                self.assertEqual(branch["width"],20)
                self.assertLess(branch["lengthMil"]*.0254,8)
                for a,b in zip(branch["points"],branch["points"][1:]):
                    for pad in pads["D7"]["pads"]:
                        if pad["net"] != "AUX":
                            self.assertGreaterEqual(seg_rect(a,b,pad_box(pad))-10,TRACK_CLEAR)
                v = plan_ground_vias(pads,(1200,1200),"REF",tracks=lanes+[branch])
                self.assertEqual(v["skipped"],[])
                via, = v["vias"]
                self.assertEqual((via["ref"],via["pin"]),("D7","2"))
                for t in lines:
                    gap = _pt_seg((via["x"],via["y"]),(t["x0"],t["y0"]),(t["x1"],t["y1"]))
                    self.assertGreaterEqual(gap - (t["width"]+VIA_DIA)/2,TRACK_CLEAR)

    def test_report_failed_leg_in_real_board_coordinates(self):
        pads,pairs,props = fixture(0)
        pair = pairs[0]
        pair["pads"][0][-1]["x"], pair["pads"][1][-1]["x"] = 609.35, 590.65
        with self.assertRaises(ValueError) as failure:
            route_pairs([pair], pads, (1200,1200), [], [], [])
        self.assertIn("D7.6(14.29,16.39) → D7.4(16.19,16.39)", str(failure.exception))
        self.assertIn("Z1.1(15.48,24.64) → Z1.2(15.00,24.64)", str(failure.exception))

    def test_detect_only_interposed_surface_power_pads(self):
        for change in ({"tht":True},{"layer":2},{"net":"OTHER"},{"x":700},{"y":670}):
            pads,pairs,props = fixture(0)
            pads["D7"]["pads"][4].update(change)
            self.assertEqual(pair_breakouts(pairs,pads,props,"REF")[1],set())
        pads,pairs,props = fixture(0)
        pairs[0]["endpoints"][1][0]="D8.4"
        self.assertEqual(pair_breakouts(pairs,pads,props,"REF")[1],set())
