"""展示页生成：内容取自运行目录，去掉本机信息，首页列出全部展示。"""
import json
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
                  "steps": [{"name": "environment", "ok": True, "seconds": 0.1, "summary": f"新建板子 {home}/Documents/LCEDA-Pro/projects/demo1/demo1.eprj3"},
                            {"name": "verify_netlist", "ok": True, "seconds": 0.0, "summary": "连接 21/21 一致，多连 0，料号不符 0"},
                            {"name": "schematic_check", "ok": True, "seconds": 1.0, "summary": f"图片 ['runs/{run.name}/schematic.png']"},
                            {"name": "plan_routing", "ok": True, "seconds": 0.5, "summary": "直连 9/12（直线 7）"}]}
        (run / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        (run / "pcb_routed.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        return run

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
