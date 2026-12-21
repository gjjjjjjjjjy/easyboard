"""Real placement/escape conflicts on both faces of a fixed outline."""
from copy import deepcopy
from importlib.util import find_spec
import unittest


@unittest.skipUnless(find_spec("scipy") and find_spec("shapely"), "optional si dependencies")
class JointTest(unittest.TestCase):
    def setUp(self):
        from shapely.geometry import box
        self.boundary = box(0,0,150,100)
        self.board = dict(copper=[1,15,16,2],pads={},lines=[],vias=[])
        self.spacing = {(a,b):2 for a in ("pad","via","track") for b in ("pad","via","track") if a<=b}
        self.poses = {}
        self.bodies = {}

    def part(self,ref,x,y,net,side=1,locked=False):
        from shapely.geometry import box
        self.board["pads"][ref] = dict(x=x,y=y,locked=locked,pads=[
            dict(num="1",net=net,x=x,y=y,w=6,h=6,rot=0,shape="RECT",tht=False,layer=side)])
        self.bodies[ref] = (side,box(x-4,y-4,x+4,y+4))

    def planner(self, **kw):
        from easyboard.design.joint import JointPlan
        return JointPlan(self.board,self.boundary,spacing=self.spacing,edge=4,via_pitch=16,
                         poses=self.poses,body_gap=1,bodies=self.bodies,**kw)

    def test_competing_vias_move_backside_blocker_and_reroute_its_link(self):
        self.part("U1",20,40,"X",locked=True)
        self.part("U2",20,52,"Y",locked=True)
        self.part("C1",65,52,"Z",2)
        self.part("C2",95,52,"Z",2)
        original = deepcopy(self.board)
        def try_both():
            p = self.planner()
            p.escape("U1.1",4,10,[(25,0)])
            p.escape("U2.1",4,10,[(25,0),(45,0)])
            p.link("C1.1","C2.1",4)
            return p.solve()
        self.assertEqual(len(try_both()["unresolved"]),1)
        self.poses = {"C1":[(78,52,0)]}
        result = try_both()
        self.assertEqual(result["unresolved"],[])
        self.assertEqual(result["poses"]["C1"]["x"],78)
        self.assertEqual(result["routes"]["U2.1"]["vias"][0]["x"],65)
        self.assertEqual(result["routes"]["C1.1→C2.1"]["lines"][0]["x0"],78)
        self.assertEqual(original,self.board)

    def test_locked_and_connected_pads_do_not_move(self):
        self.part("A",20,40,"A",locked=True)
        self.poses = {"A":[(42,50,0)]}
        with self.assertRaisesRegex(ValueError,"Locked"):
            self.planner()
        self.board["pads"]["A"]["locked"]=False
        self.board["vias"]=[dict(net="A",x=20,y=40,d=10,type=0)]
        with self.assertRaisesRegex(ValueError,"retained copper"):
            self.planner()

    def test_preserve_outline_holes_and_existing_tracks(self):
        from shapely.geometry import box
        self.boundary = self.boundary.difference(box(37,35,44,46))
        self.part("U",20,40,"X")
        self.board["lines"] = [dict(x0=9,y0=58,x1=95,y1=58,width=4,net="Y",layer=2)]
        p = self.planner()
        p.escape("U.1",4,10,[(20,0),(0,20)])
        r = p.solve()
        self.assertEqual(r["unresolved"],["U.1"])
        self.assertEqual(set(r["obstacles"]["U.1"]),{"board edge","Y"})

    def test_there_is_no_path_through_a_foreign_pad(self):
        self.part("A",20,30,"X")
        self.part("B",75,30,"X")
        self.part("C",42,30,"Z")
        p = self.planner()
        p.link("A.1","B.1",4)
        self.assertEqual(p.solve()["unresolved"],["A.1→B.1"])

    def test_adjacent_reference_and_skew_change_selected_pose(self):
        from shapely.geometry import box
        self.part("U1",20,30,"P")
        self.part("U2",20,46,"N")
        self.part("J1",65,30,"P")
        self.part("J2",85,46,"N")
        self.poses = {"J1":[(85,30,0),(76,30,0)]}
        p = self.planner(references={1:self.boundary})
        p.pair("bus",("U1.1","J1.1"),("U2.1","J2.1"),4,4,1)
        result = p.solve()
        self.assertEqual(result["poses"]["J1"]["x"],85)
        self.assertEqual(result["timing"][0]["delta"],0)
        # A gap in the reference under the direct option disqualifies it on cost.
        self.poses = {"J1":[(65,65,0)]}
        p = self.planner(references={1:self.boundary.difference(box(48,25,60,35))})
        p.link("U1.1","J1.1",4,reference=True)
        result = p.solve()
        self.assertEqual(result["poses"]["J1"]["y"],65)
        self.assertEqual(result["routes"]["U1.1→J1.1"]["uncovered"],0)

    def test_avoid_a_reference_cut_even_when_track_clearance_is_legal(self):
        self.part("A",20,30,"X")
        self.part("B",95,30,"X")
        self.part("U",55,12,"Y",side=2)
        p = self.planner(references={1:self.boundary},antipad=9)
        p.link("A.1","B.1",4,reference=True)
        p.escape("U.1",4,10,[(0,30),(0,40)])
        r = p.solve()
        self.assertEqual(r["unresolved"],[])
        self.assertEqual(r["routes"]["U.1"]["vias"][0]["y"],52)

    def test_protected_bus_is_kept_and_reports_competing_neighbour(self):
        self.part("A",20,30,"X")
        self.part("B",95,30,"X")
        self.part("U",55,12,"Y",side=2)
        p = self.planner(references={1:self.boundary},antipad=9)
        p.link("A.1","B.1",4,reference=True)
        p.escape("U.1",4,10,[(0,30)])
        result = p.solve()
        self.assertEqual(result["unresolved"],["U.1"])
        self.assertIn("A.1→B.1",result["obstacles"]["U.1"])

    def test_cli_uses_native_absolute_coordinates_and_not_a_rectangular_replacement(self):
        from easyboard.cli import main
        from contextlib import redirect_stdout
        from io import StringIO
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import json
        self.part("A",20,30,"X")
        self.part("B",75,30,"X")
        job=dict(boundary=self.boundary.__geo_interface__,edge=4,viaPitch=15,bodyGap=0,bodies={},
                 spacing={"/".join(k):v for k,v in self.spacing.items()},poses={},
                 link=[dict(start="A.1",end="B.1",width=4)])
        with TemporaryDirectory() as root:
            pcb=Path(root)/"pcb.json"
            spec=Path(root)/"task.json"
            pcb.write_text(json.dumps(self.board))
            spec.write_text(json.dumps(job))
            output=StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(["plan-joint",str(pcb),str(spec)]),0)
            self.assertEqual(json.loads(output.getvalue())["routes"]["A.1→B.1"]["length"],55)

    def test_joint_prefers_smooth_path_and_reports_turns_across_offers(self):
        from easyboard.design.joint import _segments
        p = self.planner()
        corner = _segments("X", 1, 4, [(20,20), (35,35), (50,20)])
        smooth = _segments("X", 1, 4, [(20,20), (32,32), (38,32), (50,20)])
        p.offer("path", corner, [])
        # Even a slightly less favourable alternative wins after accounting for the bend.
        p.offer("path", smooth, [], cost=3)
        result = p.solve()
        self.assertEqual(result["routes"]["path"]["lines"], smooth)
        self.assertEqual(result["traceReview"]["rightAngles"], [])

        self.board["lines"] = corner[:1]
        p = self.planner()
        p.offer("escape", corner[1:], [])
        result = p.solve()
        self.assertEqual(result["unresolved"], [])
        self.assertEqual(result["traceReview"]["rightAngles"][0]["atMil"], (35,35))
