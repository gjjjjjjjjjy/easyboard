"""展示页生成：内容取自运行目录，去掉本机信息，首页列出全部展示。"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from easyboard.showcase import build_entry, sanitize


class ShowcaseTest(unittest.TestCase):
    def make_run(self, root: Path) -> Path:
        run = root / "runs" / "20261207-010203-demo1"
        run.mkdir(parents=True)
        home = str(Path.home())
        report = {"ok": True, "boardMm": [20.5, 18.0], "pcbDrc": {"byCategory": {}}, "derating": {"checked": 5, "passed": 5},
                  "simulation": {"ok": True, "failed": [], "error": None},
                  "steps": [{"name":"simulate","ok":True,"seconds":1,"summary":"全部通过（4 项）"}, {"name": "environment", "ok": True, "seconds": 0.1, "summary": f"新建板子 {home}/Documents/LCEDA-Pro/projects/demo1/demo1.eprj3"},
                            {"name": "verify_netlist", "ok": True, "seconds": 0.0, "summary": "连接 21/21 一致，多连 0，料号不符 0"},
                            {"name": "schematic_check", "ok": True, "seconds": 1.0, "summary": f"图片 ['runs/{run.name}/schematic.png']"},
                            {"name": "plan_routing", "ok": True, "seconds": 0.5, "summary": "直连 9/12（直线 7）"}]}
        (run / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        (run / "pcb_routed.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        return run

    def test_simulation_and_drc_use_actual_verdicts(self):
        from easyboard.showcase import _facts, _reply
        step = {"name":"simulate","ok":True,"seconds":1,"summary":"仿真步骤已执行"}
        r = {"pcbDrc":{"byCategory":[]}}
        def facts():
            return _facts({"report":r,"by":{"simulate":step},"steps":[step]})
        def value(name):
            return next(v for k,v,_ in facts() if k == name)
        self.assertEqual(value("PCB DRC"),"待核")
        self.assertEqual(value("电源仿真"),"未取得结果")
        r["simulation"] = {"ok":False,"failed":["5V_OR 4.493 V"],"error":None}
        self.assertIn("1 项未通过",_reply(facts()))
        self.assertIn("5V_OR",next(d for k,_,d in facts() if k=="电源仿真"))
        r["simulation"] = {"ok":False,"failed":[],"error":"singular matrix"}
        self.assertEqual(value("电源仿真"),"仿真执行失败")
        r["simulation"] = {"ok":True,"failed":[],"error":None}
        step["summary"] = "全部通过（0 项）"
        self.assertEqual(value("电源仿真"),"未取得结果")
        step["summary"] = "全部通过（4 项）；详见 sim/sim.md"
        self.assertEqual(value("电源仿真"),"全部通过（4 项）")

    def test_local_revision_uses_native_copper_and_mount_side(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            steps = run / "steps"
            steps.mkdir()
            p = run / "report.json"
            data = json.loads(p.read_text())
            del data["boardMm"]
            data["simulation"]["loadCoverage"] = {"VBUS_A1": {"externalMa": 500}, "VBUS_A2": {"externalMa": 500}}
            drc = {"state": "passed", "totalCount": 0}
            data["pcbDrc"] = drc
            data["steps"].append({"name": "native_local_revision", "ok": True, "summary": "原板已保存"})
            p.write_text(json.dumps(data))
            detail = dict(drc, failedItems=0, violations=[], groups=[{"name": "Connection Error", "count": 0}])
            record = steps / "01_native_local_revision.json"
            record.write_text(json.dumps({"output": {"saved": True, "drc": detail}}))
            (steps / "02_native_assembly.json").write_text(json.dumps({"output": {"connectors": {"J3": {"layer": 2}}}}))
            pad = {"num": "1", "x": 400, "y": 310, "w": 32, "h": 32, "tht": True}
            readback = {"outline": [10, 20, 1010, 820], "copper": [1, 15, 16, 2], "fills": [], "vias": [], "lines": [],
                        "pads": {"J3": {"x": 400, "y": 310, "pads": [pad]}}}
            (run / "critical-copper.json").write_text(json.dumps(readback))
            (run / "spec.json").write_text(json.dumps({"pcb": {"placement": {"J3": {"atMm": [10, 8]}}}}))
            meta = root / "meta.json"
            meta.write_text(json.dumps({"slug": "revised", "title": "修订", "wish": "USB", "automaticPlacement": True}))
            page = build_entry(run, meta, root / "site")
            entry = json.loads((page.parent / "entry.json").read_text())
            self.assertEqual(entry["layers"], 4)
            self.assertIn("局部修订验收", page.read_text())
            self.assertIn("VBUS_A1 500 mA、VBUS_A2 500 mA", page.read_text())
            self.assertEqual(entry["boardMm"], [25.4, 20.3])
            self.assertEqual(entry["placement"], {"model": 1, "script": 0})
            self.assertNotIn(">J3</text>", (page.parent / "board_top.svg").read_text())
            self.assertIn(">J3</text>", (page.parent / "board_bottom.svg").read_text())
            for field, value in (("totalCount", 1), ("state", "failed"), ("failedItems", 1),
                                 ("violations", [{"errorType": "No Connection"}]), ("groups", [])):
                record.write_text(json.dumps({"output": {"saved": True, "drc": {**detail, field: value}}}))
                with self.assertRaisesRegex(ValueError, "DRC"):
                    build_entry(run, meta, root / "site")

    def test_model_versions_and_rejected_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);run=self.make_run(root);meta=root/"meta.json";site=root/"site"
            for slug,model in (("control-ds","DeepSeek"),("control-luna","GPT-6 Luna")):
                meta.write_text(json.dumps({"slug":slug,"family":"control","model":model,"wish":"USB","title":"控制板"}))
                build_entry(run,meta,site)
            page=site/"showcase/control-luna/index.html"
            self.assertIn('aria-current="page" href="../control-luna/index.html"',page.read_text())
            self.assertIn('href="../control-ds/index.html"',page.read_text())
            self.assertEqual((site/"index.html").read_text().count('class="card"'),1)
            old=page.read_bytes()
            p=run/"report.json";r=json.loads(p.read_text())
            for sim in (None,{"ok":False,"failed":["电压超限"]}):
                r["simulation"]=sim;p.write_text(json.dumps(r))
                with self.assertRaisesRegex(ValueError,"电源仿真"):
                    build_entry(run,meta,site)
                self.assertEqual(old,page.read_bytes())
            r["simulation"]={"ok": True,"failed":[]};r["pcbDrc"]={"byCategory":{"Connection Error":2}};p.write_text(json.dumps(r))
            with self.assertRaisesRegex(ValueError,"DRC"):
                build_entry(run,meta,site)
            self.assertEqual(old,page.read_bytes())

    def test_demo_number_precedes_model_priority_and_load_note(self):
        from easyboard.showcase import build_index
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            site = root / "site"
            meta = root / "meta.json"
            for number, model, order in [(10, "ds", 20), (6, "luna", 19), (6, "ds", 1), (2, "ds", 2), (1, "ds", 3)]:
                slug = f"demo{number}-{model}"
                meta.write_text(json.dumps({"slug": slug, "family": f"demo{number}", "title": slug,
                                            "order": order, "model": model, "wish": "USB"}))
                page = build_entry(run, meta, site)
            data = page.parent / "entry.json"
            entry = json.loads(data.read_text())
            entry["facts"].append(["满载复核", "超出自定预算 8.3 mA", "外接负载"])
            data.write_text(json.dumps(entry))
            html = build_index(site).read_text()
            self.assertIn('class="board-stage" href="showcase/demo1-ds/index.html"', html)
            self.assertIn("超出自定预算 8.3 mA", html)
            cards = html.split('class="card" href="showcase/')[1:]
            self.assertEqual([card.split("/")[0] for card in cards],
                             ["demo1-ds", "demo2-ds", "demo6-luna", "demo10-ds"])

    def test_routing_study_shows_only_the_current_board_and_its_copper_layers(self):
        from easyboard.showcase import build_index
        with tempfile.TemporaryDirectory() as d:
            site = Path(d) / "site"
            folder = site / "showcase" / "demo8-lbc5-6l"
            source = Path(__file__).resolve().parents[1] / "docs/showcase" / folder.name
            shutil.copytree(source, folder)
            meta = Path(d) / "meta.json"
            meta.write_text(json.dumps({"slug": "demo7", "title": "Demo 7", "wish": "USB"}))
            page = build_entry(self.make_run(Path(d)), meta, site)
            home = build_index(site).read_text()
            self.assertLess(home.index('class="card" href="showcase/demo7/'),
                            home.index('class="card" href="showcase/demo8-lbc5-6l/'))
            detail = (folder / "index.html").read_text()
            self.assertIn("$easyboard-route", detail)
            self.assertIn("保留原有器件布局", detail)
            self.assertIn("246 / 246", detail)
            self.assertNotIn("电源仿真通过", detail)
            self.assertNotIn("data-compare=", detail)
            self.assertNotIn("pcb-r2.png", home + detail)
            self.assertNotIn("优化后 R3", detail)
            study = json.loads((folder / "routing-study.json").read_text())
            readback = json.loads((folder / "readback.json").read_text())
            self.assertEqual(readback["project"], "LBC5-Independent")
            self.assertEqual([row["id"] for row in study["copper"]], list(readback["tracksByLayer"]))
            self.assertEqual(len(study["copper"]), study["layers"])
            self.assertIn(f'src="showcase/{folder.name}/independent/pcb-3d.png"', home)
            for name in ["pcb-3d.png", "pcb-native.png", *(photo[0] for photo in study["photos"])]:
                self.assertIn(f'data-layer="independent/{name}"', detail)
                self.assertTrue((folder / "independent" / name).is_file())
            for i, layer in enumerate(study["copper"], 1):
                self.assertEqual(layer["tracks"], readback["tracksByLayer"][layer["id"]])
                image = f"independent/layer-{i}.png"
                self.assertIn(f'data-copper="{image}"', detail)
                self.assertTrue((folder / image).is_file())
            for name, _ in study["links"]:
                self.assertTrue((folder / name).is_file())
                self.assertIn(f'href="{name}"', detail)
            self.assertIn("串扰仿真未完成", detail)
            record = page.parent / "entry.json"
            entry = json.loads(record.read_text())
            entry["facts"] = [row for row in entry["facts"] if row[0] != "电源仿真"]
            record.write_text(json.dumps(entry))
            self.assertNotIn("showcase/demo7/", build_index(site).read_text())
            self.assertEqual(detail, (folder / "index.html").read_text())

    def test_placement_sources_on_preserved_layout(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            meta = root / "meta.json"
            meta.write_text(json.dumps({"slug": "demo1-test", "model": "DeepSeek", "title": "USB",
                                        "wish": "USB", "automaticPlacement": True, "placementRun": "original"}))
            plan = root / "original/pcb_plan.json"
            plan.parent.mkdir()
            for rules, expected in [(["P1 板子中央", "P2 板边"], (0, 2)),
                                    (["P0 指定坐标", "P1 提示坐标"], (2, 0)),
                                    (["P1 提示坐标", "P5"], (1, 1))]:
                plan.write_text(json.dumps({"placements": [{"rule": r} for r in rules]}))
                page = build_entry(run, meta, root / "site")
                entry = json.loads((page.parent / "entry.json").read_text())
                self.assertEqual(entry["placement"], dict(zip(("model", "script"), expected)))
                self.assertIn("没有人工摆放", page.read_text())
                self.assertIn(f"模型给定 {expected[0]} 件 · 脚本计算 {expected[1]} 件",
                              (root / "site/index.html").read_text())

    def test_entry_and_index(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            meta = root / "meta.json"
            meta.write_text(json.dumps({"slug": "sensor", "title": "温湿度小板", "wish": "做一块 <小> 板", "model": "DeepSeek-V4.1-Flash",
                                        "stats": {"turns": 9, "steps": 120}}, ensure_ascii=False), encoding="utf-8")
            page = build_entry(run, meta, root / "site")
            text = page.read_text(encoding="utf-8")
            self.assertNotIn(str(Path.home()), text)                 # 本机用户目录已去掉
            self.assertNotIn("runs/2026", text)
            self.assertIn("~/Documents/LCEDA-Pro", text)
            self.assertIn("做一块 &lt;小&gt; 板", text)               # 用户原话转义
            self.assertIn("21/21", text)
            self.assertIn("网表逐脚核对", text)
            self.assertTrue((page.parent / "pcb_routed.png").exists())
            index = (root / "site" / "index.html").read_text(encoding="utf-8")
            self.assertIn("showcase/sensor/index.html", index)
            self.assertTrue((root / "site" / ".nojekyll").exists())
            self.assertTrue((root / "site" / "assets" / "site.css").exists())

    def test_multipage_schematic_keeps_export_order_and_resource_links(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            exports = run / "schematic_png"
            exports.mkdir()
            page_two = b"second export"
            page_ten = b"tenth export"
            (exports / "SCH_Project_10-P10.png").write_bytes(page_ten)
            (exports / "SCH_Project_2-P2.png").write_bytes(page_two)
            meta = root / "meta.json"
            meta.write_text(json.dumps({"slug": "sensor", "title": "温湿度小板", "wish": "做一块小板",
                                        "design": {"rows": [], "layoutReferenceRun": str(run.relative_to(root)),
                                                   "layoutNote": "布局说明", "sourceDir": "examples/sensor"}}), encoding="utf-8")
            # 示例目录与运行导出的下单文件逐字节一致（同一版）：才放示例目录的链接
            report = json.loads((run / "report.json").read_text(encoding="utf-8"))
            report["release"] = {"ok": True, "files": ["Board1_gerber.zip"]}
            (run / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
            for d_ in (run / "release", root / "examples/sensor/release"):
                d_.mkdir(parents=True)
                (d_ / "Board1_gerber.zip").write_bytes(b"gerber v1")
            page = build_entry(run, meta, root / "site")
            self.assertEqual((page.parent / "schematic-1.png").read_bytes(), page_two)
            self.assertEqual((page.parent / "schematic-2.png").read_bytes(), page_ten)
            text = page.read_text(encoding="utf-8")
            self.assertIn('href="schematic-1.png"', text)
            self.assertIn('href="schematic-2.png"', text)
            self.assertIn("examples/sensor/eda-project", text)
            # 示例目录是另一版：示例目录链接不放，本页自带的原理图链接照常
            (root / "examples/sensor/release/Board1_gerber.zip").write_bytes(b"gerber v2")
            text = build_entry(run, meta, root / "site").read_text(encoding="utf-8")
            self.assertNotIn("examples/sensor/eda-project", text)
            self.assertIn('href="schematic-2.png"', text)

    def test_promised_load_failure_preserves_previous_page(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            meta = root / "meta.json"
            case = {"spec": "../../spec.json", "externalLoadMa": {"3V3": 120}}
            meta.write_text(json.dumps({"slug":"serial","title":"串口板","wish":"外供 120 mA","fullLoadCase":case}))
            page = root / "site/showcase/serial/index.html"
            page.parent.mkdir(parents=True)
            page.write_text("正在复核")
            with patch("easyboard.showcase._external_load_replay", side_effect=ValueError("128.3 mA / 120 mA")) as replay:
                with self.assertRaisesRegex(ValueError, "128.3 mA"):
                    build_entry(run, meta, root / "site")
            self.assertEqual(replay.call_args.args[1], case)
            self.assertEqual(page.read_text(), "正在复核")

    def test_design_showcase_keeps_original_request_and_final_findings(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            report = run / "report.json"
            data = json.loads(report.read_text())
            data["steps"].append({"name": "pcb_reroute", "ok": True, "summary": "修复过程中的局部走线"})
            data["release"] = {"ok": True, "files": [], "warnings": [{"message": "核对连接器外形"}]}
            data["schematicOverlaps"] = {"pages": 3}
            data["schematicDrc"] = {"items": 2, "errors": 0}
            report.write_text(json.dumps(data))
            meta = root / "meta.json"
            wish = "做一块便携记录仪。存到卡里，固件另做。"
            review = {"title": "硬件设计", "method": "DeepSeek 通过 DSH 完成。", "summary": "设计完成。", "detail": "样机待测。"}
            meta.write_text(json.dumps({"slug": "logger", "title": "记录仪", "wish": wish, "model": "DeepSeek",
                                        "host": "DeepSeek Harness", "showProcess": False, "review": review}))
            page = build_entry(run, meta, root / "site")
            html = page.read_text()
            index = (root / "site/index.html").read_text()
            for content in (html, index):
                self.assertIn(wish, content)
                self.assertIn("DeepSeek", content)
                self.assertNotIn("修复过程", content)
                self.assertNotIn("改线前后", content)
            self.assertIn("3 页", html)
            self.assertIn("核对连接器外形", html)
            self.assertIn('id="verification"', html)
            self.assertNotIn('href="../../assets/logger/', html)
            self.assertNotIn('class="phases"', html)

    def test_native_previews_and_model_review(self):
        from easyboard.showcase import build_index

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            site, meta = root / "site", root / "meta.json"
            data = {"title": "扩展板", "wish": "双口 USB", "family": "hub", "nativeViews": True}
            for model, slug, order in [("Luna", "demo6-luna", 8), ("DeepSeek", "demo6-ds", 5)]:
                meta.write_text(json.dumps(dict(data, model=model, slug=slug, order=order)))
                for name in ["pcb-3d.png", "pcb-native.png"]:
                    (run / name).write_bytes((slug + name).encode())
                page = build_entry(run, meta, site)
                markup = page.read_text()
                self.assertIn('id="board" src="pcb-3d.png"', markup)
                self.assertIn('data-layer="pcb-native.png"', markup)
                self.assertIn('id="board-source" href="pcb-3d.png"', markup)
                for name in ["pcb-3d.png", "pcb-native.png"]:
                    self.assertEqual((page.parent / name).read_bytes(), (slug + name).encode())
            entry = site / "showcase/demo6-luna/entry.json"
            entry.write_text(json.dumps(dict(json.loads(entry.read_text()), issue="插口待修")))
            build_index(site)
            self.assertIn('src="showcase/demo6-ds/pcb-3d.png"', (site / "index.html").read_text())
            self.assertIn("Luna · 插口待修", page.read_text())
            self.assertIn('data-gallery="pcb-native.png"', (site / "index.html").read_text())
            published = page.read_bytes()
            (run / "pcb-native.png").unlink()
            with self.assertRaises(FileNotFoundError):
                build_entry(run, meta, site)
            self.assertEqual(page.read_bytes(), published)

    def test_bad_slug_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            run = self.make_run(root)
            meta = root / "meta.json"
            meta.write_text(json.dumps({"slug": "../x", "title": "t", "wish": "w"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                build_entry(run, meta, root / "site")

    def test_sanitize(self):
        self.assertEqual(sanitize(f"{Path.home()}/a runs/20261207-010203-x/b.png"), "~/a b.png")


if __name__ == "__main__":
    unittest.main()
