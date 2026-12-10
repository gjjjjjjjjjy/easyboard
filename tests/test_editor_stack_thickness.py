import unittest
from easyboard.design.differential import measure_stack
from easyboard.fab import profile
from easyboard.release import render_md


class PhysicalStackTests(unittest.TestCase):
    def test_order_copper_and_dielectric_thickness(self):
        ids=[1,15,16,2]
        target=profile(4)["stackups"]["JLC04161H-3313"]["layers"]
        layers=[{"layerId":ids[i//2] if i%2==0 else 360+i,"kind":"copper" if i%2==0 else "dielectric","thickness":mm/.0254} for i,(_,mm) in enumerate(target)]
        rows=measure_stack({"unit":"mil","layers":layers},ids,target)
        self.assertTrue(rows["editorThicknessMatches"])
        layers[2]["thickness"]=1.378
        rows=measure_stack({"unit":"mil","layers":layers},ids,target)
        self.assertFalse(rows["editorThicknessMatches"])
        self.assertTrue(rows["editorPhysicalStackupComplete"])
        self.assertFalse(rows["thicknessComparison"][2]["matches"])
        f=dict(reference="JLC04161H-3313",nominalMm=1.6,matches=False,rows=rows["thicknessComparison"])
        md=render_md("trial",{"ok":True,"items":[],"stats":{"physicalStackup":f}},[])
        self.assertIn("编辑器与订板目标有差异",md)
        self.assertIn("| L2 铜 | 0.0152 | 0.035 |",md)
        for subset,unit in [(layers,"inch"),(layers[:-1],"mil"),(list(reversed(layers)),"mil")]:
            value=measure_stack({"unit":unit,"layers":subset},ids,target)
            self.assertIsNone(value["editorThicknessMatches"])
            self.assertFalse(value["editorPhysicalStackupComplete"])
