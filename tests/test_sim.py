"""电源网络仿真（ngspice）：参数解析、模型生成；装了 ngspice 时跑通三块示例板。"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from easyboard.design.spec import DesignSpec
from easyboard.sim import brief, build_model, find_ngspice, ngspice_error, parse_values, simulate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ("stm32-min", "stm32-ldo", "ch340-usb-serial")


def load(name):
    return DesignSpec.load(ROOT / f"examples/{name}/spec.json"), json.loads((ROOT / f"tests/fixtures/{name}.parts.json").read_text(encoding="utf-8"))


class ParseTest(unittest.TestCase):
    def test_native_parts_step_and_raw_mapping_produce_identical_netlist(self):
        from easyboard.cli import read_part_records
        spec, raw = load("stm32-ldo")
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)/"parts.json"
            for payload in (raw, {"name":"resolve_parts", "ok":True, "output":raw}):
                p.write_text(json.dumps(payload))
                self.assertEqual(build_model(spec, read_part_records(p, spec))["netlist"],
                                 build_model(spec, raw)["netlist"])
            for payload in ({"name":"symbol_geometry","ok":True,"output":raw},
                            {"name":"resolve_parts","ok":False,"output":raw},
                            {"name":"resolve_parts","ok":True}, {}):
                p.write_text(json.dumps(payload))
                with self.assertRaises(ValueError):
                    read_part_records(p, spec)

    def test_values(self):
        self.assertEqual(parse_values("5.1kΩ"), [5100.0])
        self.assertEqual(parse_values("1.8V~2.4V"), [1.8, 2.4])
        self.assertEqual(parse_values("1.1V@(800mA)"), [1.1, 0.8])
        self.assertAlmostEqual(parse_values("100nF")[0], 1e-7)
        self.assertEqual(parse_values("3.3V；5V"), [3.3, 5.0])


class ModelTest(unittest.TestCase):
    def test_buck_loss_uses_the_efficiency_used_for_input_power(self):
        from easyboard.sim import check
        spec, parts = load("stm32-ldo")
        model = build_model(spec, parts)
        reg, = model["meta"]["regulators"]
        reg.update(kind="buck", efficiency=.85)
        current = "i("+reg["vsense"]+")"
        readings = {"v(5v)":5., "v(3v3)":3.3, current:.25}
        checks = {c["item"]:c for c in check(model, readings, spec)}
        self.assertIn("0.146 W",checks[reg["ref"]+" 估计变换损耗"]["message"])
        self.assertNotIn(reg["ref"]+" 压差余量",checks)
        del readings[current]
        self.assertTrue(any(not c["ok"] and c["item"]==reg["ref"]+" 输出电流"
                            for c in check(model,readings,spec)))

    def test_external_load_cannot_make_an_unmodeled_mcu_disappear(self):
        from easyboard.sim import check
        spec, parts = load("stm32-ldo")
        mcu = next(part for part in spec.parts if part.ref == "U1")
        params = parts[mcu.lcsc]["params"]
        params.pop("Current - Supply", None)
        spec.net_props["3V3"].update(externalLoadMa=120, typicalMa=100, currentMa=200)
        model = build_model(spec, parts)
        fails = [c for c in check(model, {}, spec) if c["item"] == "3V3 板载负载覆盖"]
        self.assertEqual(len(fails), 1)
        self.assertFalse(fails[0]["ok"])
        self.assertIn("U1", fails[0]["message"])
        params["Current - Supply"] = "25mA"
        fixed = build_model(spec, parts)
        self.assertIn("IU1_3v3 3v3 0 DC 0.025", fixed["netlist"])
        self.assertEqual(fixed["meta"].get("omittedLoads", []), [])

    def test_tokmas_tja1051t3_current_is_assigned_to_each_verified_supply_pin(self):
        from easyboard.design.spec import Part
        spec, parts = load("stm32-ldo")
        spec.parts.append(Part("U3", "C5342108"))
        spec.nets["5V"].append("U3.3")
        spec.nets["3V3"].append("U3.5")
        spec.nets["SWDIO"].append("U3.1")
        spec.nets["SWCLK"].append("U3.2")
        parts["C5342108"] = {
            "manufacturer": "Tokmas(托克马斯)",
            "manufacturerPart": "TJA1051T/3",
            "params": {"Manufacturer": "Tokmas(托克马斯)", "Manufacturer Part": "TJA1051T/3",
                       "Current - Supply": "70mA"},
        }

        model = build_model(spec, parts)
        self.assertIn("IU3_5v 5v 0 DC 0.07", model["netlist"])
        self.assertIn("IU3_3v3 3v3 0 DC 0.0005", model["netlist"])
        self.assertNotIn("IU3_3v3 3v3 0 DC 0.07", model["netlist"])
        loads = {item["net"]: item for item in model["meta"]["currentLoads"] if item["ref"] == "U3"}
        self.assertEqual(loads["5V"]["pins"][0]["domain"], "VCC")
        self.assertEqual(loads["5V"]["pins"][0]["currentA"], .07)
        self.assertEqual(loads["3V3"]["pins"][0]["domain"], "VIO")
        self.assertEqual(loads["3V3"]["pins"][0]["currentA"], .0005)

    def test_same_name_current_data_is_not_reused_for_a_different_manufacturer(self):
        from easyboard.design.spec import Part
        spec, parts = load("stm32-ldo")
        spec.parts.append(Part("U3", "C5342108"))
        spec.nets["5V"].append("U3.3")
        spec.nets["3V3"].append("U3.5")
        spec.nets["SWDIO"].append("U3.1")
        spec.nets["SWCLK"].append("U3.2")
        parts["C5342108"] = {
            "manufacturer": "NXP",
            "manufacturerPart": "TJA1051T/3",
            "params": {"Manufacturer": "NXP", "Manufacturer Part": "TJA1051T/3",
                       "Current - Supply": "70mA"},
        }

        model = build_model(spec, parts)
        self.assertNotIn("IU3_3v3 3v3 0 DC 0.07", model["netlist"])
        self.assertIn("no exact-model per-pin current data was verified", " ".join(model["assumptions"]))
        self.assertTrue(model["meta"].get("unmappedSupplyCurrents"))

    def test_st_usb_clamp_uses_datasheet_leakage_at_usb_max_voltage(self):
        from easyboard.design.spec import Part
        from easyboard.sim import check
        spec, parts = load("stm32-ldo")
        spec.parts.append(Part("U6", "C7519"))
        spec.nets["5V"].append("U6.5")
        spec.nets["GND"].append("U6.2")
        parts["C7519"] = {"manufacturer": "ST(意法半导体)", "manufacturerPart": "USBLC6-2SC6"}
        model = build_model(spec, parts)
        load_u6 = next(row for row in model["meta"]["currentLoads"] if row["ref"] == "U6")
        self.assertEqual(load_u6["currentA"], 150e-9)
        for voltage, ok in [(5.25, True), (5.30, False)]:
            checks = check(model, {"v(5v)": voltage}, spec)
            self.assertEqual(next(c["ok"] for c in checks if c["item"] == "U6.5 钳位端工作电压"), ok)

    def test_msksemi_usb_esd_vbus_leakage_is_not_a_budget_share(self):
        from easyboard.design.spec import Part
        spec, parts = load("stm32-ldo")
        spec.parts.append(Part("U6", "C2830148"))
        spec.nets["5V"].append("U6.5")
        spec.nets["GND"].append("U6.2")
        spec.nets["SWDIO"].extend(("U6.1", "U6.6"))
        spec.nets["SWCLK"].extend(("U6.3", "U6.4"))
        parts["C2830148"] = {
            "manufacturer": "MSKSEMI(美森科)",
            "manufacturerPart": "MSUSBLC6-2SC6",
            "params": {"Manufacturer": "MSKSEMI(美森科)", "Manufacturer Part": "MSUSBLC6-2SC6",
                       "Reverse Leakage Current (Ir)": "1uA"},
        }

        model = build_model(spec, parts)
        self.assertIn("IU6_5v 5v 0 DC 1e-06", model["netlist"])
        self.assertNotIn("IU6_5v 5v 0 DC 0.1", model["netlist"])
        leak_load = next(item for item in model["meta"]["currentLoads"] if item["ref"] == "U6")
        self.assertEqual(leak_load["currentA"], 1e-6)
        self.assertEqual(leak_load["pins"][0]["domain"], "VBUS ESD clamp")
        from easyboard.sim import check
        for voltage, ok in ((4.98, True), (5.25, False)):
            checks = check(model, {"v(5v)": voltage}, spec)
            verdict = next(c for c in checks if c["item"] == "U6.5 钳位端工作电压")
            self.assertEqual(verdict["ok"], ok)


    def test_one_contact_header_and_umw_clamp_on_usb_supply(self):
        from easyboard.design.spec import Part
        spec, parts = load("stm32-ldo")
        spec.parts.extend([Part("TP1", "C492400"), Part("D8", "C2687116")])
        spec.nets["5V"].extend(["TP1.1", "D8.5"])
        spec.nets["GND"].append("D8.2")
        spec.nets["SWCLK"].extend(["D8.1", "D8.6"])
        spec.nets["SWDIO"].extend(["D8.3", "D8.4"])
        parts["C492400"] = {"params": {"Pin Structure": "1x1P", "Number of Pins": "1P"}}
        parts["C2687116"] = {"manufacturer": "UMW(友台半导体)", "manufacturerPart": "USBLC6-2SC6"}
        spec.net_props["5V"]["externalLoadMa"] = 30
        model = build_model(spec, parts)
        self.assertNotIn("ITP1", model["netlist"])
        self.assertIn("ID8_5v 5v 0 DC 1e-07", model["netlist"])
        self.assertIn("Iexternal_5v 5v 0 DC 0.03", model["netlist"])

    def test_msksemi_esd_leakage_mapping_requires_exact_manufacturer(self):
        from easyboard.design.spec import Part
        spec, parts = load("stm32-ldo")
        spec.parts.append(Part("U6", "C2830148"))
        spec.nets["5V"].append("U6.5")
        spec.nets["GND"].append("U6.2")
        spec.nets["SWDIO"].extend(("U6.1", "U6.6"))
        spec.nets["SWCLK"].extend(("U6.3", "U6.4"))
        spec.net_props["5V"]["typicalMa"] = 100
        parts["C2830148"] = {
            "manufacturer": "Different manufacturer",
            "manufacturerPart": "MSUSBLC6-2SC6",
            "params": {"Manufacturer": "Different manufacturer", "Manufacturer Part": "MSUSBLC6-2SC6",
                       "Reverse Leakage Current (Ir)": "1uA"},
        }

        model = build_model(spec, parts)
        self.assertNotIn("IU6_5v 5v 0 DC 1e-06", model["netlist"])
        self.assertIn("IU6_5v 5v 0 DC 0.1", model["netlist"])

    def test_same_supply_path_measures_the_connector_fuse_and_both_loads(self):
        from easyboard.design.spec import Part
        from easyboard.sim import run_ngspice
        spec,parts=load("stm32-ldo")
        spec.parts += [Part("F80","C845156"),Part("Q80","C2940629"),Part("R80","C999991"),Part("J80","C999992")]
        spec.nets["5V"].remove("J1.1")
        spec.nets["5V"]+=["Q80.2","J80.1"]
        spec.nets.update(RAW=["J1.1","F80.1"], FUSED=["F80.2","Q80.3"], GATE=["Q80.1","R80.1"])
        spec.nets["GND"]+=["R80.2","J80.2"]
        spec.pin_names["Q80"]={"1":"G","2":"S","3":"D"}
        spec.net_props["5V"].update(source="J1",externalLoadMa=1000,currentMa=1200)
        spec.net_props.update({n:{"kind":"power","voltageV":5,"currentMa":1500} for n in ("RAW","FUSED")})
        parts["C999991"]={"params":{"Value":"100kΩ"}}
        model=build_model(spec,parts)
        self.assertNotIn("unmodeledSupplyPaths",model["meta"])
        self.assertIn("Rfuse_F80 raw fused 0.103",model["netlist"])
        self.assertIn("Rpmos_Q80 fused 5v 0.052",model["netlist"])
        self.assertNotIn("Vsrc_J80",model["netlist"])
        self.assertEqual(model["netlist"].count("\nVsrc_"),1)
        if find_ngspice():
            with tempfile.TemporaryDirectory() as tmp:
                cir=Path(tmp)/"test.cir";cir.write_text(model["netlist"])
                solve=run_ngspice(cir)
            self.assertTrue(solve["ok"],solve.get("error"))
            vals=solve["values"]
            self.assertGreater(vals["v(raw)"]-vals["v(fused)"],0.1)
            self.assertGreater(vals["v(fused)"]-vals["v(5v)"],0.05)
            self.assertLess(vals["i(vsrc_j1_raw)"],-1.0)

    def test_resettable_fuse_uses_recovered_maximum_resistance(self):
        from types import SimpleNamespace
        from easyboard.design.spec import Part
        from easyboard.dc_supply import supply_paths
        spec=SimpleNamespace(parts=[Part("F1","C146252")],pin_names={})
        elements,notes,_,graph,_,_,_=supply_paths(spec,{"F1":{"1":"VBUS","2":"V5"}},{},{"VBUS","V5"},str,None)
        self.assertEqual(elements,["Rfuse_F1 VBUS V5 0.75"])
        self.assertIn("R1max",notes[0])
        self.assertEqual(graph["VBUS"],{"V5"})
        self.assertEqual(graph["V5"],{"VBUS"})

    def test_parallel_supply_branch_cannot_hide_missing_fuse_model(self):
        from easyboard.dc_supply import supply_paths
        from easyboard.design.spec import Part
        from types import SimpleNamespace
        spec=SimpleNamespace(parts=[Part("F1","C845156"),Part("PF2","Ctest")],pin_names={})
        pins={ref:{"1":"VBUS","2":"VIN"} for ref in ("F1","PF2")}
        parts={"Ctest":{"params":{"Hold Current":"500mA","Resistance - Initial (Ri) (Min)":"150mΩ"}}}
        def run():
            return supply_paths(spec,pins,parts,{"VBUS","VIN"},str,None)
        elements,_,_,links,_,_,missing=run()
        self.assertEqual(links["VBUS"],{"VIN"})
        self.assertEqual(len(elements),1)
        self.assertIn("PF2 (Ctest)",missing[0])
        parts["Ctest"]["params"]["Resistance - Post Trip (R1) (Max)"]="750mΩ"
        self.assertEqual(run()[0][1],"Rfuse_PF2 VBUS VIN 0.75")
        self.assertEqual(run()[-1],[])

    def test_replacement_series_parts_use_their_own_datasheet_limits(self):
        from easyboard.design.spec import Part
        from easyboard.dc_supply import supply_paths
        from types import SimpleNamespace
        s=SimpleNamespace(parts=[Part("F1","C553930"),Part("Q1","C5122042")],
            pin_names={"Q1":{"1":"G","2":"S","3":"D"}})
        pins={"F1":{"1":"IN","2":"FUSED"},"Q1":{"1":"GATE","2":"OUT","3":"FUSED"},"R5":{"1":"GATE","2":"0"}}
        elements,notes,used,links,outputs,devices,unresolved=supply_paths(s,pins,{},{"IN","FUSED","OUT"},str,None)
        self.assertEqual(elements,["Rfuse_F1 IN FUSED 0.041","Rpmos_Q1 FUSED OUT 0.02"])
        self.assertEqual(devices[0]["resistanceOhm"],.020)
        self.assertEqual(used,{"F1","Q1"})
        self.assertIn("最大冷态电阻"," ".join(notes))
        s.parts[0].lcsc="C999999"
        self.assertNotIn("F1",supply_paths(s,pins,{},{"IN","FUSED","OUT"},str,None)[2])

    def test_rectifier_output_test_header_is_not_a_source(self):
        from easyboard.design.spec import Part
        spec, parts = load("stm32-ldo")
        spec.parts.extend([Part("D71","C8678"), Part("J71","C990001")])
        spec.nets["5V"].remove("J1.1")
        spec.nets["5V"].extend(["D71.1","J71.1"])
        spec.nets["GND"].append("J71.2")
        spec.nets["RAW"] = ["J1.1","D71.2"]
        spec.net_props["5V"].pop("source", None)
        spec.net_props["RAW"] = {"source":"J1","voltageV":5,"kind":"power","currentMa":500}
        parts["C8678"] = {"params":{"Current - Rectified":"3A","Voltage - Forward(Vf@If)":"550mV@3A"}}
        native = {p.lcsc: {"pins":[]} for p in spec.parts}
        native["C8678"] = {"pins":[{"pinNumber":"1","pinName":"K"},{"pinNumber":"2","pinName":"A"}]}
        model = build_model(spec, parts, symbols=native)
        self.assertIn("Brect_D71 raw 5v", model["netlist"])
        self.assertNotIn("Vsrc_J71", model["netlist"])
        self.assertNotIn("unmodeledSupplyPaths", model["meta"])
        for label in ("C", "Cathode"):
            native["C8678"]["pins"][0]["pinName"] = label
            labeled = build_model(spec, parts, symbols=native)
            self.assertIn("Brect_D71 raw 5v", labeled["netlist"])
            self.assertNotIn("Vsrc_J71", labeled["netlist"])
        unknown = build_model(spec, parts)
        self.assertNotIn("Vsrc_J71", unknown["netlist"])
        self.assertIn("D71 (C8678)", " ".join(unknown["meta"]["unmodeledSupplyPaths"]))

    def test_hub_internal_regulator_still_checks_actual_input_pin_operating_range(self):
        from easyboard.sim import check
        spec, parts = load("stm32-ldo")
        from easyboard.design.spec import Part
        spec.parts.append(Part("U81","C9359"))
        spec.nets["5V"].append("U81.20")
        spec.nets["3V3"].append("U81.21")
        spec.nets["GND"].append("U81.1")
        model = build_model(spec, parts)
        matched = [i for i in model["meta"]["ics"] if i["ref"]=="U81" and "domain" in i]
        self.assertEqual({i["pin"]:i["vrange"] for i in matched},{"20":"4.5V~5.5V","21":"3.0V~3.6V"})
        tested = check(model, {"v(5v)":4.444, "v(3v3)":3.3}, spec)
        self.assertFalse(next(c for c in tested if c["item"]=="U81.20 VDD5 供电")["ok"])

    def test_zero_ohm_signal_links_use_independent_equipotential_constraints(self):
        spec,parts=load("stm32-ldo")
        from easyboard.design.spec import Part
        for ref,a,b in (("R80","A","B"),("R81","B","C"),("R82","C","A")):
            spec.parts.append(Part(ref=ref,lcsc="C00000"))
            spec.nets.setdefault(a,[]).append(ref+".1")
            spec.nets.setdefault(b,[]).append(ref+".2")
        parts["C00000"]={"params":{"Value":"0Ω"}}
        net=build_model(spec,parts)["netlist"]
        self.assertIn("Vlink_R80 a b DC 0",net)
        self.assertIn("Vlink_R81 b c DC 0",net)
        self.assertNotIn("Vlink_R82",net)
        self.assertNotIn("RR80 ",net)
        if find_ngspice():
            with tempfile.TemporaryDirectory() as tmp:
                self.assertTrue(simulate(spec,parts,Path(tmp))["ok"])

    def test_inferred_upstream_connector_does_not_inject_voltage_after_a_fuse(self):
        spec,parts=load("stm32-ldo")
        from easyboard.design.spec import Part
        inp="5V"
        connector=next(pin for pin in spec.nets[inp] if pin.split(".")[0].startswith(("J","H")))
        ref=connector.split(".")[0]
        spec.parts.append(Part(ref="F80",lcsc="C00001"))
        spec.nets[inp].remove(connector)
        spec.nets[inp].append("F80.2")
        spec.nets["RAW"]=[connector,"F80.1"]
        spec.net_props[inp]["source"]=ref
        model=build_model(spec,parts)
        self.assertNotIn(f"Vsrc_{ref}_{inp.lower()} ",model["netlist"])
        self.assertTrue(any(inp in m for m in model["meta"]["unmodeledSupplyPaths"]))

    def test_ldo_model(self):
        spec, parts = load("stm32-ldo")
        m = build_model(spec, parts)
        self.assertIn("BU2", m["netlist"])            # 稳压器行为模型
        self.assertIn("Vdrv_U1_2", m["netlist"])      # PC13 驱动 LED，按点亮建模
        self.assertTrue(any("U1 没有供电电流参数" in a for a in m["assumptions"]))

    def test_rail_current_with_outward_connector_is_not_charged_to_the_chip(self):
        """网络电流里含经接口流出的部分（如充电器输出网络上的电池充电电流）时，合计成整路一个负载，总量不变，
        但不写成「芯片耗电 300 mA」。没有对外接口的电源照旧按芯片分摊。"""
        spec, parts = load("stm32-ldo")          # 3V3 上有排针 H1 对外供电
        m = build_model(spec, parts)
        self.assertIn("Irest_3v3 3v3 0 DC 0.3", m["netlist"])
        self.assertNotIn("IU1_3v3", m["netlist"])
        self.assertTrue(any("对外接口 H1" in a and "不是芯片自身的耗电" in a for a in m["assumptions"]))
        spec, parts = load("stm32-min")          # 3V3 上没有对外接口
        m = build_model(spec, parts)
        self.assertIn("IU1_3v3 3v3 0 DC 0.1", m["netlist"])
        self.assertTrue(any("U1 没有供电电流参数，按 3V3 的设计电流分摊 100 mA" in a for a in m["assumptions"]))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_stated_external_load_is_included_without_an_unmodeled_chip(self):
        spec, parts = load("stm32-ldo")
        spec.parts = [p for p in spec.parts if p.ref != "U1"]
        spec.nets = {net: [pin for pin in ends if not pin.startswith("U1.")] for net, ends in spec.nets.items()}
        spec.nets["GND"].extend(spec.nets.pop("LED"))
        spec.net_props["3V3"].update(externalLoadMa=50, currentMa=50)
        with tempfile.TemporaryDirectory() as d:
            res = simulate(spec, parts, Path(d))
            model = (Path(d) / "sim.cir").read_text(encoding="utf-8")
        self.assertIn("Iexternal_3v3 3v3 0 DC 0.05", model)
        self.assertTrue(any("3V3 外部负载 50 mA" in a for a in res["assumptions"]))
        current = next(c for c in res["checks"] if c["item"] == "U2 输出电流")
        self.assertGreaterEqual(float(current["message"].split()[0]), 50)
        budget = next(c for c in res["checks"] if c["item"] == "3V3 满载电流预算")
        self.assertFalse(budget["ok"])
        self.assertIn("含外部 50 mA", budget["message"])

    def test_external_load_does_not_count_twice_in_unknown_chip_budget(self):
        spec, parts = load("stm32-ldo")
        spec.net_props["3V3"]["externalLoadMa"] = 50
        model = build_model(spec, parts)["netlist"]
        self.assertIn("Iexternal_3v3 3v3 0 DC 0.05", model)
        self.assertIn("IU1_3v3 3v3 0 DC 0.25", model)
        self.assertNotIn("Irest_3v3", model)

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_examples_pass(self):
        for name in EXAMPLES:
            spec, parts = load(name)
            with tempfile.TemporaryDirectory() as d:
                res = simulate(spec, parts, Path(d))
            self.assertTrue(res["ok"], (name, [c for c in res["checks"] if not c["ok"]]))
            if name == "stm32-ldo":
                head = next(c for c in res["checks"] if c["item"] == "U2 压差余量")
                self.assertIn("器件参数压差 1.1 V", head["message"])

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_floating_nets_are_anchored(self):
        """没有直流通路到地的网络（如 RS-485 的 A / B / TERM 只经电容、终端电阻相连）要锚定，否则工作点不唯一，
        稳压器电流会被解成安培级假值（rs485-3v3 实测 1849.5 mA；去掉锚定后本例解出 3.3 A，而 5 V 源只给 0.59 A）。"""
        from easyboard.sim import run_ngspice
        d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
        parts = json.loads((ROOT / "tests/fixtures/stm32-ldo.parts.json").read_text(encoding="utf-8"))
        d["parts"] += [{"ref": "CA", "lcsc": "C1525"}, {"ref": "CB", "lcsc": "C1525"}, {"ref": "RT", "lcsc": "C11702"}]
        d["nets"].update({"A": ["CA.1", "RT.1"], "B": ["CB.1", "RT.2"], "TERM": ["CA.2", "CB.2"]})
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "spec.json"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            m = build_model(DesignSpec.load(p), parts)
            for n in ("a", "b", "term"):
                self.assertIn(f"RLEAK_{n} {n} 0 1e9", m["netlist"])
            cir = Path(t) / "sim.cir"
            cir.write_text(m["netlist"], encoding="utf-8")
            v = run_ngspice(cir)["values"]
        i_reg, i_src = v["i(vsu2)"], -v["i(vsrc_j1_5v)"]
        self.assertLess(i_reg, 0.35)                       # 3V3 设计电流 300 mA + LED
        self.assertAlmostEqual(i_reg, i_src, delta=0.005)  # 线性稳压器：输入电流 ≈ 输出电流


def shared_low_side(t):
    """stm32-ldo 上加一路：3V3 → RA / RB → LEDA / LEDB → 共阴极 LK → Q1（N 沟道 MOS）漏极，源极接地。"""
    d = json.loads((ROOT / "examples/stm32-ldo/spec.json").read_text(encoding="utf-8"))
    parts = json.loads((ROOT / "tests/fixtures/stm32-ldo.parts.json").read_text(encoding="utf-8"))
    parts["C2997136"] = {"params": {"RDS(on)": "59mΩ@2.5V", "Type": "N沟道"}}
    d["parts"] += [{"ref": r, "lcsc": c} for r, c in (("RA", "C11702"), ("RB", "C11702"), ("LEDA", "C2286"), ("LEDB", "C2286"),
                                                     ("Q1", "C2997136"), ("RG", "C25744"))]
    d["nets"]["3V3"] += ["RA.1", "RB.1"]
    d["nets"]["GND"] += ["Q1.2", "RG.2"]
    d["nets"].update({"LA": ["RA.2", "LEDA.1"], "LB": ["RB.2", "LEDB.1"], "LK": ["LEDA.2", "LEDB.2", "Q1.3"], "GATE": ["Q1.1", "RG.1"]})
    p = Path(t) / "spec.json"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    return DesignSpec.load(p), parts


class DriverAndFailureTest(unittest.TestCase):
    def test_shared_low_side_driver_is_one_source(self):
        """一颗 MOS 带多颗 LED：只建一个驱动源（重名器件 ngspice 会拒绝整个网表）；接在阴极一侧按输出低，内阻取 RDS(on)。"""
        with tempfile.TemporaryDirectory() as t:
            m = build_model(*shared_low_side(t))
        drv = [x for x in m["netlist"].splitlines() if x.startswith(("Vdrv_Q1_3 ", "Rdrv_Q1_3 "))]
        self.assertEqual(drv, ["Vdrv_Q1_3 drv_q1_3 0 DC 0", "Rdrv_Q1_3 drv_q1_3 lk 0.059"])
        self.assertTrue(any(a.startswith("Q1.3 驱动 LEDA、LEDB：按点亮建模（输出低") for a in m["assumptions"]))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_shared_low_side_leds_light(self):
        with tempfile.TemporaryDirectory() as t:
            res = simulate(*shared_low_side(t), Path(t) / "sim")
        self.assertTrue(res["ok"], res.get("error") or [c for c in res["checks"] if not c["ok"]])
        for ref in ("LEDA", "LEDB"):
            self.assertIn(f"{ref} 电流", [c["item"] for c in res["checks"]])

    def test_ngspice_error_line(self):
        log = ("Circuit: * x\n\nError on line 46 or its substitute:\n  vdrv_q1_3 drv_q1_3 0 dc 0\ndevice already exists, bail out\n"
               "    Simulation interrupted due to error!\n")
        self.assertEqual(ngspice_error(log), "Error on line 46 or its substitute: vdrv_q1_3 drv_q1_3 0 dc 0 device already exists, bail out")
        self.assertIsNone(ngspice_error("Circuit: * x\nv(3v3) = 3.300000e+00\n"))

    @unittest.skipUnless(find_ngspice(), "未安装 ngspice")
    def test_ngspice_failure_is_not_a_pass(self):
        """网表有错时不能报「全部通过（0 项）」：simulate 判失败，brief 以 ✗ 开头，流水线摘要写仿真失败。"""
        from easyboard.pipeline import RunLog, run_sim
        spec, parts = load("stm32-ldo")
        good = build_model(spec, parts)
        dup = next(x for x in good["netlist"].splitlines() if x.startswith("Vdrv_"))
        bad = {**good, "netlist": good["netlist"].replace(dup, dup + "\n" + dup)}
        with tempfile.TemporaryDirectory() as t, mock.patch("easyboard.sim.build_model", return_value=bad), \
                contextlib.redirect_stdout(io.StringIO()):
            res = simulate(spec, parts, Path(t) / "sim")
            self.assertFalse(res["ok"])
            self.assertIn("device already exists", res["error"])
            self.assertTrue(brief(res)[0].startswith("✗ ngspice 运行失败"))
            self.assertIn("仿真失败", (Path(t) / "sim/sim.md").read_text(encoding="utf-8"))
            log, report = RunLog(Path(t), "x"), {}
            run_sim(log, report, spec, parts)
        self.assertTrue(log.steps[-1]["summary"].startswith("⚠ 仿真失败，没有核对任何一项"))
        self.assertFalse(report["simulation"]["ok"])

    def test_zero_checks_is_not_a_pass(self):
        spec, parts = load("stm32-ldo")
        empty = {"ok": True, "values": {"temp": 27.0}, "log": "temp = 27", "exe": "ngspice"}
        with tempfile.TemporaryDirectory() as t, mock.patch("easyboard.sim.run_ngspice", return_value=empty):
            res = simulate(spec, parts, Path(t))
        self.assertFalse(res["ok"])
        self.assertIn("0 项", res["error"])


if __name__ == "__main__":
    unittest.main()
