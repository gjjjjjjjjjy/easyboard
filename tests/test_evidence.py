"""验收材料（easyboard evidence）：多页原理图在 schematic_png/ 下，要按页序拷成 schematic-1.png …，与 showcase 同名。"""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from easyboard.cli import copy_evidence, main
from easyboard.digest import schematic_images


def run_dir(root: Path, pages: list[str] | None) -> Path:
    run = root / "20261208-100000-demo"
    (run / "sim").mkdir(parents=True)
    (run / "report.md").write_text(f"运行目录 {Path.home()}/runs/x\n", encoding="utf-8")
    (run / "sim" / "sim.md").write_text("仿真\n", encoding="utf-8")
    if pages is None:
        (run / "schematic.png").write_bytes(b"single")
    else:
        (run / "schematic_png").mkdir()
        for name in pages:
            (run / "schematic_png" / name).write_bytes(name.encode())
    return run


class EvidenceTest(unittest.TestCase):
    def test_multi_page_schematic_is_copied_in_page_order(self):
        pages = ["SCH_S5_10-P10.png", "SCH_S5_2-P2.png", "SCH_S5_1-P1.png"]
        with TemporaryDirectory() as t:
            run, dst = run_dir(Path(t), pages), Path(t) / "evidence"
            dst.mkdir()
            (dst / "schematic.png").write_bytes(b"stale single page")
            (dst / "schematic_notes.png").write_bytes(b"keep")
            n = copy_evidence(run, dst)
            self.assertEqual(n, 5)
            self.assertFalse((dst / "schematic.png").exists())
            self.assertEqual([(dst / f"schematic-{i}.png").read_bytes() for i in (1, 2, 3)],
                             [b"SCH_S5_1-P1.png", b"SCH_S5_2-P2.png", b"SCH_S5_10-P10.png"])
            self.assertTrue((dst / "schematic_notes.png").exists())
            self.assertNotIn(str(Path.home()), (dst / "report.md").read_text(encoding="utf-8"))
            self.assertTrue((dst / "sim.md").exists())

    def test_single_page_replaces_old_pages(self):
        with TemporaryDirectory() as t:
            run, dst = run_dir(Path(t), None), Path(t) / "evidence"
            dst.mkdir()
            (dst / "schematic-2.png").write_bytes(b"stale page")
            copy_evidence(run, dst)
            self.assertEqual(sorted(p.name for p in dst.glob("schematic*.png")), ["schematic.png"])
            self.assertEqual((dst / "schematic.png").read_bytes(), b"single")

    def test_single_page_in_schematic_png_keeps_plain_name(self):
        with TemporaryDirectory() as t:
            run = run_dir(Path(t), ["SCH_S1_1-P1.png"])
            self.assertEqual([(s.name, n, c) for s, n, c in schematic_images(run)], [("SCH_S1_1-P1.png", "schematic.png", "原理图")])


    def test_command_keeps_same_named_boards_separate_and_skips_release_only_runs(self):
        with TemporaryDirectory() as t:
            root = Path(t)
            runs = root / "runs"
            for example, project in (("sensor", "sensor-project"), ("adapter", "adapter-project")):
                spec = root / "examples" / example / "spec.json"
                spec.parent.mkdir(parents=True)
                spec.write_text(json.dumps({
                    "project": {"name": project, "board": "Board1"},
                    "parts": [{"ref": "R1", "lcsc": "C1"}],
                }), encoding="utf-8")

            for name, report, pages in (
                ("20261208-100000-sensor", {"project": "sensor-project", "ids": {"boardName": "Board1"}}, 2),
                ("20261208-100100-adapter", {"project": "adapter-project", "board": "Board1"}, 1),
                ("20261208-100200-release", {"project": "sensor-project", "board": "Board1"}, 0),
            ):
                run = runs / name
                run.mkdir(parents=True)
                (run / "report.json").write_text(json.dumps({**report, "ok": True}), encoding="utf-8")
                (run / "report.md").write_text(name, encoding="utf-8")
                if pages:
                    (run / "netlist.enet").write_text("{}", encoding="utf-8")
                if pages == 1:
                    (run / "schematic.png").write_bytes(b"adapter")
                if pages == 2:
                    folder = run / "schematic_png"
                    folder.mkdir()
                    (folder / "SCH_1-P1.png").write_bytes(b"sensor first")
                    (folder / "SCH_2-P2.png").write_bytes(b"sensor second")

            with patch("easyboard.cli.__file__", str(root / "easyboard" / "cli.py")), redirect_stdout(StringIO()):
                self.assertEqual(main(["evidence", "--runs", str(runs)]), 0)
            out = root / "docs" / "evidence"
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["adapter", "sensor"])
            self.assertEqual((out / "adapter" / "schematic.png").read_bytes(), b"adapter")
            self.assertEqual((out / "sensor" / "schematic-1.png").read_bytes(), b"sensor first")
            self.assertEqual((out / "sensor" / "schematic-2.png").read_bytes(), b"sensor second")
            self.assertEqual((out / "sensor" / "report.md").read_text(encoding="utf-8"), "20261208-100000-sensor")


if __name__ == "__main__":
    unittest.main()
