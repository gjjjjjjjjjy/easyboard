import unittest, tempfile
from pathlib import Path
from easyboard.design.spec import DesignSpec
from easyboard.design.power import power_tree
from easyboard.sim import build_model, simulate, find_ngspice

class AdjustableBuckBoost(unittest.TestCase):
    def specimen(self, upper='698kΩ', break_l=False):
        self.spec=DesignSpec.from_dict({"project":{"name":"converter"},"parts":[{"ref":r,"lcsc":l} for r,l in [('J1','C1'),('U1','C2071354'),('L2','C2'),('R7','C3'),('R8','C4'),('J2','C5')]],
          "nets":{"VIN":["J1.1","U1.12","U1.14"],"VOUT":["U1.7","J2.1","R7.1"],"FB":["R7.2","U1.5","R8.1"],
                  "GND":["U1.4","U1.10","U1.15","U1.1","J1.2","J2.2","R8.2"],"VAUX":["U1.3"],
                  "SW1":["U1.11","L2.1"],"SW2":["U1.9"]+([] if break_l else ["L2.2"])},
          "netProps":{"VIN":{"kind":"power","source":"J1","voltageV":5,"currentMa":1500},
                      "VOUT":{"kind":"power","source":"U1","voltageV":5.1,"currentMa":1100,"externalLoadMa":1000}}})
        self.parts={"C3":{"params":{"Value":upper}},"C4":{"params":{"Value":"130kΩ"}}}
        return build_model(self.spec,self.parts)

    def test_divider_and_inductor_define_model(self):
        m=self.specimen()
        self.assertEqual(power_tree(self.spec)["regulators"]["U1"]["kind"],"buckBoost")
        self.assertAlmostEqual(m["meta"]["regulators"][0]["vout"],.8*(1+698/130))
        altered=self.specimen("130kΩ")
        self.assertAlmostEqual(altered["meta"]["regulators"][0]["vout"],1.6)
        invalid=self.specimen(break_l=True)
        self.assertIn("电感",invalid["meta"]["unmodeledSupplyPaths"][0])

    @unittest.skipUnless(find_ngspice(),"ngspice")
    def test_full_load_boost_conserves_power(self):
        self.specimen()
        with tempfile.TemporaryDirectory() as folder:
            results=simulate(self.spec,self.parts,Path(folder))
            self.assertTrue(results["ok"],results["checks"])
            text=next(c["message"] for c in results["checks"] if c["item"]=="U1 输入支路电流")
            self.assertAlmostEqual(float(text.split()[0]),1230,delta=6)
