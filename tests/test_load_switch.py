import tempfile
import unittest
from pathlib import Path
from easyboard.design.power import power_tree
from easyboard.design.spec import DesignSpec
from easyboard.sim import build_model, find_ngspice, simulate


def dual():
    return DesignSpec.from_dict({"project":{"name":"dual-port"},
        "parts":[{"ref":r,"lcsc":c} for r,c in (("U1","C473357"),("J1","C492401"),("J2","C492401"),("J3","C492401"))],
        "nets":{"5V":["J1.1","U1.2","U1.3","U1.4","U1.5"],"VBUS1":["U1.9","J2.1"],"VBUS2":["U1.8","J3.1"],
                "GND":["J1.2","J2.2","J3.2","U1.1","U1.11"]},
        "netProps":{"5V":{"source":"J1","kind":"power","voltageV":5,"currentMa":1200},
                    **{n:{"kind":"power","voltageV":5,"currentMa":500,"externalLoadMa":500} for n in ("VBUS1","VBUS2")}}})


class DualSwitch(unittest.TestCase):
    def test_two_ports_use_the_actual_input_and_separate_outputs(self):
        spec=dual();tree=power_tree(spec)
        self.assertNotIn("U1",tree["regulators"])
        self.assertEqual([c["out"] for c in tree["loadSwitches"]["U1"]["channels"]],["VBUS1","VBUS2"])
        self.assertEqual(tree["rails"]["VBUS2"]["source"],["U1"])
        m=build_model(spec,{})
        self.assertEqual([c["ronOhm"] for c in m["meta"]["switches"]],[.07,.07])
        self.assertEqual(len(m["meta"]["sources"]),1)
        self.assertNotIn("BU1 ",m["netlist"])

    def test_exact_single_port_automotive_dbv(self):
        spec = DesignSpec.from_dict({"project":{"name":"single-port"},"parts":[{"ref":"U1","lcsc":"C130055"}],
            "nets":{"5V":["U1.1","U1.3"], "GND":["U1.2"], "VBUS":["U1.6"]},
            "netProps":{"VBUS":{"kind":"power","voltageV":5}}})
        ch, = power_tree(spec)["loadSwitches"]["U1"]["channels"]
        self.assertEqual((ch["in"],ch["out"],ch["enable"],ch["ronOhm"]), ("5V","VBUS","5V",0.135))

    def test_slew_controlled_input_uses_one_series_dc_path(self):
        spec = DesignSpec.from_dict({
            "project": {"name": "usb-input"},
            "parts": [{"ref": "J1", "lcsc": "C165948"}, {"ref": "U7", "lcsc": "C131941"}],
            "nets": {"VBUS": ["J1.A4B9", "U7.1", "U7.3"], "USB_5V": ["U7.6"], "GND": ["U7.2"]},
            "netProps": {"VBUS": {"kind": "power", "voltageV": 5, "source": "J1"},
                         "USB_5V": {"kind": "power", "voltageV": 5, "source": "U7"}},
        })
        model = build_model(spec, {})
        channel, = model["meta"]["switches"]
        self.assertEqual((channel["in"], channel["out"], channel["enable"]), ("VBUS", "USB_5V", "VBUS"))
        self.assertEqual(channel["ronOhm"], 0.116)
        self.assertEqual([source["ref"] for source in model["meta"]["sources"]], ["J1"])

    def test_two_ports_share_one_upstream_budget(self):
        spec = dual()
        spec.net_props["5V"]["currentMa"] = 800
        t = power_tree(spec)
        self.assertTrue(any(c["rail"] == "5V" and "1000 mA" in c["message"] for c in t["checks"]))
        self.assertIn(("U1", "2"), t["trunk"])
        self.assertIn(("U1", "3"), t["trunk"])

    def test_vbus_sense_and_receiver_vio_are_loads(self):
        spec = DesignSpec.from_dict({"project":{"name":"sense"},"parts":[{"ref":"U1","lcsc":"C8734"},
            {"ref":"U3","lcsc":"C5342108"},{"ref":"U5","lcsc":"C51118"}],
            "nets":{"5V":["U3.3","U5.1"],"3V3":["U1.9","U3.5","U5.5"],"GND":["U1.8","U3.2","U5.2"],
                    "VBUS_SENSE":["U1.29"]},"netProps":{"VBUS_SENSE":{"kind":"signal","voltageV":2.5},
                    "3V3":{"kind":"power","source":"U5"}}})
        tree = power_tree(spec)
        self.assertEqual(set(tree["regulators"]), {"U5"})
        self.assertNotIn("VBUS_SENSE", tree["rails"])
        self.assertIn("U3", tree["rails"]["3V3"]["loads"])

    def test_grounded_enable_exposes_disabled_channel(self):
        spec=dual()
        spec.nets["5V"].remove("U1.4")
        spec.nets["GND"].append("U1.4")
        m=build_model(spec,{})
        self.assertEqual(len(m["meta"]["switches"]),1)
        self.assertIn("VBUS1",m["meta"]["disabledOutputs"][0])

    @unittest.skipUnless(find_ngspice(),"ngspice required")
    def test_each_port_supplies_half_an_amp(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=simulate(dual(),{},Path(tmp))
        for n in ("VBUS1","VBUS2"):
            item=next(c for c in result["checks"] if c["item"]==n+" 满载电流预算")
            self.assertTrue(item["ok"],item)
            self.assertIn("500.0 mA",item["message"])
