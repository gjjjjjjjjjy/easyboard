"""发版核对：用编辑器真实导出的 stm32-min 文件（4.1.126）做基线，再逐项改坏，确认每类错误都能报出来。"""
import io
import json
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from easyboard import release
from easyboard.design.spec import DesignSpec

FIX = Path(__file__).parent / "fixtures" / "release"
ROOT = Path(__file__).resolve().parents[1]


def load() -> dict:
    return {"gerber": (FIX / "stm32-min.gerber.zip").read_bytes(), "bom": (FIX / "stm32-min.bom.csv").read_bytes(),
            "cpl": (FIX / "stm32-min.cpl.csv").read_bytes(), "ipc": (FIX / "stm32-min.356a").read_bytes()}


SPEC = DesignSpec.load(ROOT / "examples" / "stm32-min" / "spec.json")
PCB = json.loads((FIX / "stm32-min.pads.json").read_text(encoding="utf-8"))


def edit_text(data: bytes, fn) -> bytes:
    """UTF-16 的 csv 改文本后再编回 UTF-16（带 BOM）。"""
    return fn(release.decode_text(data)).encode("utf-16")


def edit_zip(data: bytes, fn) -> bytes:
    """fn(名称, 文本) → 新文本；返回 None 表示删掉该文件。"""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as zin, zipfile.ZipFile(out, "w") as zout:
        for info in zin.infolist():
            raw = zin.read(info)
            try:
                new = fn(info.filename, raw.decode("utf-8"))
            except UnicodeDecodeError:
                new = raw.decode("latin-1")
            if new is not None:
                zout.writestr(info.filename, new.encode("utf-8"))
    return out.getvalue()


def codes(res, level=None) -> list[str]:
    return sorted({i["code"] for i in res["items"] if level is None or i["level"] == level})


class BaselineTest(unittest.TestCase):
    def test_top_layer_check_reads_editor_net_names_arcs_and_vias(self):
        spec = replace(SPEC, net_props={"SWCLK": {"topOnly": True}})
        pads = {}
        for endpoint in spec.nets["SWCLK"]:
            ref, pin = endpoint.split(".")
            pads.setdefault(ref, {"pads": []})["pads"].append({"num": pin, "net": "$2N7"})
        pcb = {"pads": pads, "lines": [{"net": "$2N7", "layer": 1}], "arcs": [], "vias": []}
        items = []
        metrics = release._check_top_routes(spec, pcb, items)
        self.assertEqual(items, [])
        self.assertEqual(metrics["SWCLK"]["pcbNet"], "$2N7")
        pcb["arcs"].append({"net": "$2N7", "layer": 2})
        pcb["vias"].append({"net": "$2N7"})
        metrics = release._check_top_routes(spec, pcb, items)
        self.assertEqual(metrics["SWCLK"]["layers"], [1, 2])
        self.assertEqual(metrics["SWCLK"]["vias"], 1)
        self.assertEqual(items[0]["level"], "error")

    def test_real_export_passes(self):
        res = release.check(load(), SPEC, PCB, {"C8734": "Extended Part", "C1525": "Basic Part"})
        self.assertTrue(res["ok"], res["items"])
        self.assertEqual(codes(res, "error"), [])
        self.assertEqual(codes(res, "warn"), [])
        st = res["stats"]
        self.assertEqual((st["bom"]["rows"], st["bom"]["parts"], st["cpl"]["rows"]), (6, 9, 9))
        self.assertAlmostEqual(st["gerber"]["outline"]["width"], 19.0, delta=0.01)
        self.assertAlmostEqual(st["gerber"]["outline"]["height"], 25.5, delta=0.01)
        self.assertTrue(st["ipc"]["compared"] and not st["ipc"]["problems"])
        self.assertEqual(st["cpl"]["tht"], ["H1"])                         # 排针不会被贴片，要提示
        self.assertIn("扩展库", release.summarize(res))

    def test_works_without_spec_or_pcb(self):
        res = release.check(load())
        self.assertTrue(res["ok"], res["items"])

    def test_gerber_parsing(self):
        layers = {ly["ext"]: ly for ly in release.gerber_layers(load()["gerber"])}
        for ext in ("GTL", "GBL", "GTS", "GBS", "GTO", "GKO", "DRL"):
            self.assertIn(ext, layers)
        self.assertNotIn("TXT", layers)                                   # 下单说明、飞针 json 不是图层
        ext = release.outline_extent(layers["GKO"]["text"])
        self.assertTrue(ext["closed"])
        self.assertAlmostEqual(ext["maxX"], 18.9992, places=3)
        self.assertEqual(release.drill_stats(layers["DRL"]["text"])["m48"], True)


class BomTest(unittest.TestCase):
    def run_bom(self, fn, **kw):
        files = load()
        files["bom"] = edit_text(files["bom"], fn)
        return release.check(files, SPEC, PCB, **kw)

    def test_mpn_suffix_or_empty_lcsc_is_error(self):
        res = self.run_bom(lambda t: t.replace("C25744", "0402WGF1002TCE.1"))
        self.assertIn("R11", codes(res, "error"))
        self.assertFalse(res["ok"])
        res = self.run_bom(lambda t: t.replace("\tC11702\t", "\t\t"))
        self.assertIn("R11", codes(res, "error"))

    def test_lcsc_differs_from_spec(self):
        res = self.run_bom(lambda t: t.replace("C25744", "C11702"))
        msg = " ".join(i["message"] for i in res["items"] if i["code"] == "R11")
        self.assertIn("R1", msg)
        self.assertIn("规格里是 C25744", msg)

    def test_quantity_must_match_designators(self):
        res = self.run_bom(lambda t: t.replace("\t4\t100nF\tC1,C2,C3,C4", "\t3\t100nF\tC1,C2,C3,C4"))
        self.assertIn("R12", codes(res, "error"))

    def test_missing_and_extra_parts(self):
        res = self.run_bom(lambda t: "\n".join(ln for ln in t.split("\n") if "\tU1\t" not in ln))
        self.assertIn("R10", codes(res, "error"))
        self.assertIn("U1", " ".join(i["message"] for i in res["items"] if i["code"] == "R10"))
        res = self.run_bom(lambda t: t + "7\t1\t10kΩ\tR9\tR0402\t10kΩ\tX\tY\tC25744\tLCSC\n")
        self.assertIn("R10", codes(res, "warn"))

    def test_duplicate_designator(self):
        res = self.run_bom(lambda t: t + "7\t1\t10kΩ\tR1\tR0402\t10kΩ\tX\tY\tC25744\tLCSC\n")
        self.assertIn("R12", codes(res, "error"))

    def test_empty_bom(self):
        files = load()
        files["bom"] = "No.\tQuantity\n".encode("utf-16")
        self.assertIn("R10", codes(release.check(files, SPEC, PCB), "error"))


class CplTest(unittest.TestCase):
    def run_cpl(self, fn):
        files = load()
        files["cpl"] = edit_text(files["cpl"], fn)
        return release.check(files, SPEC, PCB)

    def test_designators_must_match_bom(self):
        res = self.run_cpl(lambda t: "\r\n".join(ln for ln in t.split("\r\n") if not ln.startswith('"R2"')))
        self.assertIn("R20", codes(res, "error"))

    def test_outside_board(self):
        res = self.run_cpl(lambda t: t.replace('"11.521mm"', '"31.521mm"', 1))
        msg = " ".join(i["message"] for i in res["items"] if i["code"] == "R21")
        self.assertIn("C1", msg)

    def test_missing_layer_angle_or_coordinate(self):
        res = self.run_cpl(lambda t: t.replace('"T"\t"180"', '"T"\t""', 1))
        self.assertIn("R22", codes(res, "error"))
        res = self.run_cpl(lambda t: t.replace('"6.309mm"', '"abc"', 1))
        self.assertIn("R22", codes(res, "error"))

    def test_mil_units_are_converted(self):
        row = release.parse_cpl('Designator\tFootprint\tMid X\tMid Y\tLayer\tRotation\tSMD\n"C1"\t"C0402"\t"1000mil"\t"500mil"\t"T"\t"90"\t"Yes"\n')[0]
        self.assertAlmostEqual(row["x"], 25.4)
        self.assertAlmostEqual(row["y"], 12.7)


class GerberTest(unittest.TestCase):
    def test_six_layer_release_checks_all_inner_layers(self):
        files = load()
        spec = replace(SPEC, copper_layers=6)
        pcb = {**PCB, "copper": [1, 15, 16, 17, 18, 2]}
        source = next(layer["text"] for layer in release.gerber_layers(files["gerber"]) if layer["ext"] == "GTL")
        flashes = "%FSLAX46Y46*%\n%MOMM*%\n%ADD10C,0.6*%\nG54D10*\nX1000Y1000D03*\nM02*\n"
        buffer = io.BytesIO(files["gerber"])
        with zipfile.ZipFile(buffer, "a") as dst:
            for i in range(1, 5):
                dst.writestr(f"Gerber_InnerLayer{i}.G{i}", source if i in (1, 4) else flashes)
        files["gerber"] = buffer.getvalue()
        result = release.check(files, spec, pcb)
        self.assertTrue(result["ok"], result["items"])
        self.assertEqual(result["stats"]["gerber"]["copperLayers"], ["GTL", "G1", "G2", "G3", "G4", "GBL"])
        self.assertEqual(result["stats"]["gerber"]["innerLayersWithoutTracesOrPours"], ["G2", "G3"])
        self.assertIn("内层 G2、G3 未走线、未铺铜", release.summarize(result))
        self.assertTrue(any(i["level"] == "info" and "铜覆盖" in i["message"] for i in result["items"]))
        bad = edit_zip(files["gerber"], lambda name, text: None if name.endswith(".G3") else flashes if name.endswith(".G4") else text)
        result = release.check({**files, "gerber": bad}, spec, pcb)
        errors = [item["message"] for item in result["items"] if item["level"] == "error"]
        self.assertTrue(any(".G3" in message for message in errors), errors)
        self.assertTrue(any(".G4" in message and "没有铜皮" in message for message in errors), errors)

    def test_eight_layer_release_requires_four_inner_ground_planes(self):
        files = load()
        spec = replace(SPEC, copper_layers=8)
        pcb = {**PCB, "copper": [1, 15, 16, 17, 18, 19, 20, 2]}
        source = next(layer["text"] for layer in release.gerber_layers(files["gerber"]) if layer["ext"] == "GTL")
        empty = "%FSLAX46Y46*%\n%MOMM*%\nM02*\n"
        buffer = io.BytesIO(files["gerber"])
        with zipfile.ZipFile(buffer, "a") as dst:
            for i in range(1, 7):   # G1 / G3 / G4 / G6 是 L2 / L4 / L5 / L7 参考地；G2 / G5 内层信号可以为空
                dst.writestr(f"Gerber_InnerLayer{i}.G{i}", source if i in (1, 3, 4, 6) else empty)
        files["gerber"] = buffer.getvalue()
        result = release.check(files, spec, pcb)
        self.assertTrue(result["ok"], result["items"])
        self.assertEqual(result["stats"]["gerber"]["copperLayers"], ["GTL", "G1", "G2", "G3", "G4", "G5", "G6", "GBL"])
        bad = edit_zip(files["gerber"], lambda name, text: empty if name.endswith(".G3") else text)
        errors = [i["message"] for i in release.check({**files, "gerber": bad}, spec, pcb)["items"] if i["level"] == "error"]
        self.assertTrue(any(".G3" in m and "没有铜皮" in m for m in errors), errors)

    def run_gerber(self, fn):
        files = load()
        files["gerber"] = edit_zip(files["gerber"], fn)
        return release.check(files, SPEC, PCB)

    def test_missing_required_layer(self):
        res = self.run_gerber(lambda n, t: None if n.endswith(".GTS") else t)
        self.assertIn("R01", codes(res, "error"))
        self.assertIn("顶层阻焊", " ".join(i["message"] for i in res["items"] if i["code"] == "R01"))

    def test_empty_copper_layer(self):
        def strip(n, t):
            return "\n".join(ln for ln in t.splitlines() if "D01" not in ln and "D03" not in ln and "G36" not in ln) + "\n" if n.endswith(".GBL") else t
        res = self.run_gerber(strip)
        self.assertIn("R01", codes(res, "error"))

    def test_empty_bottom_silkscreen_is_fine(self):
        res = release.check(load(), SPEC, PCB)
        self.assertNotIn("GBO", " ".join(i["message"] for i in res["items"]))

    def test_truncated_file(self):
        res = self.run_gerber(lambda n, t: t.replace("M02*", "") if n.endswith(".GTL") else t)
        self.assertIn("R02", codes(res, "error"))

    def test_drill_without_header_and_missing_drill(self):
        res = self.run_gerber(lambda n, t: t.replace("M48", "") if n.endswith(".DRL") else t)
        self.assertIn("R02", codes(res, "error"))
        res = self.run_gerber(lambda n, t: None if n.endswith(".DRL") else t)
        self.assertIn("R03", codes(res, "error"))

    def test_outline_not_closed_and_size_mismatch(self):
        res = self.run_gerber(lambda n, t: t.replace("G01X0Y0D01*", "") if n.endswith(".GKO") else t)
        self.assertIn("R03", codes(res, "error"))
        pcb = {**PCB, "outline": [0, 0, 1000, 1000]}
        res = release.check(load(), SPEC, pcb)
        self.assertIn("板框", " ".join(i["message"] for i in res["items"] if i["code"] == "R03"))

    def test_bad_zip(self):
        files = load()
        files["gerber"] = b"not a zip"
        self.assertIn("R01", codes(release.check(files, SPEC, PCB), "error"))


class IpcTest(unittest.TestCase):
    def run_ipc(self, fn):
        files = load()
        files["ipc"] = fn(files["ipc"].decode("utf-8")).encode("utf-8")
        return release.check(files, SPEC, PCB)

    def test_parse_fixed_columns(self):
        ipc = release.parse_ipc(load()["ipc"].decode("utf-8"))
        self.assertEqual(ipc["pins"]["C1.2"], "GND")
        self.assertEqual(ipc["pins"]["C1.1"], "3V3")
        self.assertIn("U1.1", ipc["nets"]["3V3"])

    def test_short_between_nets(self):
        res = self.run_ipc(lambda t: t.replace("327GND              C1    -2", "3273V3              C1    -2"))
        msg = " ".join(i["message"] for i in res["items"] if i["code"] == "R50")
        self.assertIn("短路", msg)

    def test_split_net(self):
        res = self.run_ipc(lambda t: t.replace("327GND              C1    -2", "327NOPE              C1    -2"))
        msg = " ".join(i["message"] for i in res["items"] if i["code"] == "R50")
        self.assertIn("拆成", msg)

    def test_pad_missing_in_pcb(self):
        res = self.run_ipc(lambda t: "\n".join(ln for ln in t.split("\n") if not ln.startswith("327GND              C1    -2")))
        self.assertIn("R50", codes(res, "error"))

    def test_long_pad_names_are_renamed_by_editor(self):
        # Type-C 的 A1B12 / B1A12 在编辑器导出的 IPC 里叫 T1 / T2（4.1.126 实测），不能当成多接的引脚
        spec = DesignSpec.load(ROOT / "examples" / "ch340-usb-serial" / "spec.json")
        out: list = []
        from easyboard.release import _check_ipc, parse_ipc
        info = _check_ipc(parse_ipc((FIX / "ch340-usb-serial.356a").read_text(encoding="utf-8")), spec.nets, out)
        self.assertEqual(out, [])
        self.assertTrue(info["compared"])

    def test_without_spec_only_format_is_checked(self):
        files = load()
        res = release.check(files, None, None)
        self.assertEqual(res["stats"]["ipc"]["compared"], False)
        files["ipc"] = b"garbage"
        self.assertIn("R50", codes(release.check(files), "warn"))


class ExportFailureTest(unittest.TestCase):
    def test_failed_file_is_a_warning(self):
        files = load()
        del files["ipc"]
        res = release.check(files, SPEC, PCB, failed={"ipc": "接口返回空"})
        self.assertIn("R90", codes(res, "warn"))
        self.assertTrue(res["ok"])


class ExtendedTest(unittest.TestCase):
    ROWS = [
        {"lcsc": "C1545", "refs": ["C9"], "mpn": "0402CG100J500NT", "value": "10pF", "footprint": "C0402"},      # 常用器件表里的扩展库 10 pF C0G 50 V
        {"lcsc": "C1525", "refs": ["C1", "C2"], "mpn": "CL05B104KO5NNNC", "value": "100nF", "footprint": "C0402"},
        {"lcsc": "C999999999", "refs": ["C7"], "mpn": "X", "value": "10pF", "footprint": "C0402"},               # 不在表里，编辑器说是扩展库
    ]

    def test_counts_kinds_and_suggests_same_value_same_package_basic(self):
        rep = release.extended_report(self.ROWS, {"C999999999": "Extended Part"})
        self.assertEqual([x["lcsc"] for x in rep["extended"]], ["C1545", "C999999999"])
        self.assertEqual([x["lcsc"] for x in rep["basic"]], ["C1525"])
        sug = {s["from"]: s for s in rep["suggestions"]}
        self.assertEqual(sug["C1545"]["to"], "C32949")                      # 同值同封装的 C0G 50 V 基础库
        self.assertEqual(sug["C1545"]["caveat"], "")
        self.assertIn("C999999999", sug)                                    # 不在表里：按 BOM 的值与封装推断，并提醒自己核对耐压
        self.assertIn("核对", sug["C999999999"]["caveat"])

    def test_no_amounts_are_written(self):
        rep = release.check(load(), SPEC, PCB, {"C8734": "Extended Part"})
        text = " ".join(i["message"] for i in rep["items"] if i["code"] == "R30")
        self.assertIn("DFM-02", text)
        self.assertNotIn("元", text)


class WriteTest(unittest.TestCase):
    def test_files_and_utf8_copies(self):
        with tempfile.TemporaryDirectory() as d:
            names = release.write_files(Path(d), "stm32-min", load())
            self.assertEqual(sorted(names), ["stm32-min.356a", "stm32-min_BOM.csv", "stm32-min_BOM.utf8.csv", "stm32-min_CPL.csv",
                                             "stm32-min_CPL.utf8.csv", "stm32-min_gerber.zip"])
            self.assertEqual((Path(d) / "stm32-min_BOM.csv").read_bytes()[:2], b"\xff\xfe")          # 原始文件保持编辑器导出的 UTF-16
            utf8 = (Path(d) / "stm32-min_BOM.utf8.csv").read_text(encoding="utf-8")
            self.assertIn("STM32F103C8T6", utf8)
            self.assertIn("10kΩ", utf8)
            self.assertNotIn("\r", utf8)
            self.assertEqual((Path(d) / "stm32-min_gerber.zip").read_bytes(), load()["gerber"])      # zip 原样保存

    def test_unsafe_board_name(self):
        with tempfile.TemporaryDirectory() as d:
            names = release.write_files(Path(d), "a b/c", {"bom": load()["bom"]})
            self.assertIn("a_b_c_BOM.csv", names)

    def test_report_markdown(self):
        res = release.check(load(), SPEC, PCB)
        md = release.render_md("stm32-min", res, ["x"])
        self.assertIn("结果：通过", md)
        self.assertIn("R30", md)


class ProvenanceTest(unittest.TestCase):
    """下单文件出自哪一次运行、哪一版规格：单独的 release 在运行记录目录里找最近一次改这块板的 build / modify。"""

    def runs(self, root: Path, name: str, report: dict) -> Path:
        d = root / name
        (d / "steps").mkdir(parents=True)
        (d / "report.json").write_text(json.dumps(report), encoding="utf-8")
        return d

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.runs(self.root, "20261201-100000-demo", {"project": "demo", "ok": True, "specSha256": "a" * 16,
                                                     "ids": {"pcbUuid": "P1", "boardName": "Board1"}})
        self.runs(self.root, "20261202-100000-demo-modify", {"project": "demo", "ok": True, "specSha256": "b" * 16,
                                                            "targetMode": "modify", "board": "Board1",
                                                            "ids": {"pcbUuid": "P1", "boardName": "Board1"}})
        self.runs(self.root, "20261203-100000-demo", {"project": "demo", "ok": True, "specSha256": "c" * 16,
                                                     "ids": {"pcbUuid": "P2", "boardName": "Board2"}})
        self.rel = self.runs(self.root, "20261204-100000-Board1-release", {})
        self.report = {"project": "demo", "board": "Board1"}

    def tearDown(self):
        self.tmp.cleanup()

    def test_release_inside_build_is_this_run(self):
        info, items = release.provenance(self.rel, {"ids": {"pcbUuid": "P1"}, "specSha256": "d" * 16}, "P1", "Board1", "d" * 16)
        self.assertEqual((info["buildRun"], info["specMatchesBuild"], items), (str(self.rel), True, []))

    def test_latest_modify_of_same_board_and_spec_match(self):
        info, items = release.provenance(self.rel, self.report, "P1", "Board1", "b" * 16)
        self.assertEqual(Path(info["buildRun"]).name, "20261202-100000-demo-modify")
        self.assertTrue(info["specMatchesBuild"])
        self.assertEqual(items, [])

    def test_older_spec_is_error(self):
        info, items = release.provenance(self.rel, self.report, "P1", "Board1", "a" * 16)
        self.assertFalse(info["specMatchesBuild"])
        self.assertEqual(codes({"items": items}, "error"), ["R92"])

    def test_failed_latest_run_warns(self):
        self.runs(self.root, "20261203-120000-demo-modify", {"project": "demo", "ok": False, "error": "KeyError '1'",
                                                            "specSha256": "b" * 16, "ids": {"pcbUuid": "P1"}})
        _, items = release.provenance(self.rel, self.report, "P1", "Board1", "b" * 16)
        self.assertEqual(codes({"items": items}), ["R93"])

    def test_attempt_stopped_while_claiming_the_editor_is_not_the_source_of_a_release(self):
        self.runs(self.root,"20261203-125900-demo-modify",{"project":"demo","targetMode":"modify","board":"Board1",
            "ok":False,"specSha256":"d"*16,"steps":[{"name":"lint","ok":True},
            {"name":"environment","ok":True},{"name":"claim_session","ok":False}]})
        info,items=release.provenance(self.rel,self.report,"P1","Board1","d"*16)
        self.assertEqual(Path(info["buildRun"]).name,"20261202-100000-demo-modify")
        self.assertEqual(codes({"items":items},"error"),["R92"])

    def test_old_modify_without_ids_matches_by_project_and_board(self):
        self.runs(self.root, "20261203-130000-demo-modify", {"project": "demo", "ok": True, "targetMode": "modify", "board": "Board1"})
        info, items = release.provenance(self.rel, self.report, "P1", "Board1", "b" * 16)
        self.assertEqual(Path(info["buildRun"]).name, "20261203-130000-demo-modify")
        self.assertEqual(codes({"items": items}, "warn"), ["R92"])

    def test_without_spec_or_record(self):
        _, items = release.provenance(self.rel, self.report, "P1", "Board1", None)
        self.assertEqual(codes({"items": items}, "info"), ["R92"])
        _, items = release.provenance(self.rel, self.report, "P9", "Board9", "b" * 16)
        self.assertEqual(codes({"items": items}, "warn"), ["R91"])

    def test_spec_fingerprint_ignores_key_order_only(self):
        d = json.loads((ROOT / "examples" / "stm32-min" / "spec.json").read_text(encoding="utf-8"))
        same = json.loads(json.dumps(dict(reversed(list(d.items())))))
        self.assertEqual(DesignSpec.from_dict(d).fingerprint, DesignSpec.from_dict(same).fingerprint)
        changed = json.loads(json.dumps(d))
        net = next(iter(changed["nets"]))
        changed["nets"][net] = changed["nets"][net][:-1]
        self.assertNotEqual(DesignSpec.from_dict(d).fingerprint, DesignSpec.from_dict(changed).fingerprint)


if __name__ == "__main__":
    unittest.main()
