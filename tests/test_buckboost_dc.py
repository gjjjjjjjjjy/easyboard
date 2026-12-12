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


class TPS63802SteadyState(unittest.TestCase):
    def specimen(self, switching_node=True):
        nets = {"5V_IN": ["J1.1", "U1.10", "U1.1", "U1.2"],
                "5V_OUT": ["U1.6", "J2.1", "R1.1"], "FB": ["R1.2", "U1.4", "R2.1"],
                "GND": ["U1.3", "U1.8", "J1.2", "J2.2", "R2.2"],
                "LX1": ["U1.9", "L1.1"], "LX2": ["U1.7", "L1.2"]}
        switch = {"kind": "power", "voltageV": 5.05, "currentMa": 1450, "switchingNode": switching_node}
        props = {"5V_IN": {"kind": "power", "source": "J1", "voltageV": 5, "currentMa": 1500},
                 "5V_OUT": {"kind": "power", "source": "U1", "voltageV": 5.05, "currentMa": 1200,
                            "externalLoadMa": 1000}, "LX1": switch, "LX2": switch}
        spec = DesignSpec.from_dict({"project": {"name": "tps63802"},
                "parts": [{"ref": ref, "lcsc": lcsc} for ref, lcsc in
                          [("J1", "C1"), ("U1", "C2845237"), ("L1", "C2"), ("R1", "C3"),
                           ("R2", "C4"), ("J2", "C5")]], "nets": nets, "netProps": props})
        return spec, {"C3": {"params": {"Value": "91kΩ"}}, "C4": {"params": {"Value": "10kΩ"}}}

    def test_switch_copper_is_kept_out_of_dc_rail_checks(self):
        spec, parts = self.specimen()
        tree = power_tree(spec)
        self.assertNotIn("LX1", tree["rails"])
        self.assertNotIn("LX2", tree["rails"])
        self.assertEqual(tree["regulators"]["U1"]["pinsOut"], ["6"])
        self.assertAlmostEqual(build_model(spec, parts)["meta"]["regulators"][0]["vout"], 5.05)
        spec, parts = self.specimen(switching_node=False)
        self.assertIn("开关网络", build_model(spec, parts)["meta"]["unmodeledSupplyPaths"][0])

    @unittest.skipUnless(find_ngspice(), "ngspice")
    def test_5v_full_load_draws_power_from_vin(self):
        spec, parts = self.specimen()
        with tempfile.TemporaryDirectory() as folder:
            result = simulate(spec, parts, Path(folder))
        self.assertTrue(result["ok"], result["checks"])
        row = next(c for c in result["checks"] if c["item"] == "U1 输入支路电流")
        self.assertAlmostEqual(float(row["message"].split()[0]), 1218, delta=8)
