"""官方 NGspice 扩展的工作点和面板提交分开验收。"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from easyboard.cli import main
from easyboard.eda.ngspice import op_values


class NativeSimulation(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]
    args = ["sim", str(root / "examples/stm32-ldo/spec.json"),
            "--parts", str(root / "tests/fixtures/stm32-ldo.parts.json")]

    def test_op_vectors_and_missing_measurement(self):
        raw = {"protocolVersion": 2, "currentPlot": "op1", "plots": [{"name": "op1", "vectors": [
            {"name": "V(3V3)", "vectorType": 3, "real": [3.3]},
            {"name": "out", "vectorType": 3, "real": [1.]},
            {"name": "VSU2#branch", "vectorType": 4, "real": [0.3]},
            {"name": "@rr1[i]", "vectorType": 4, "real": [0.001]}]}]}
        want = {"v(3v3)": 3.3, "v(out)": 1., "i(vsu2)": 0.3, "@rr1[i]": 0.001}
        self.assertEqual(op_values(raw, list(want)), want)
        with self.assertRaisesRegex(ValueError, "缺少"):
            op_values(raw, ["i(vmissing)"])
        vectors = raw["plots"][0]["vectors"]
        vectors.append({"name": "V(out)", "vectorType": 3, "real": [2.]})
        with self.assertRaisesRegex(ValueError, "重复"):
            op_values(raw, list(want))
        vectors.pop()
        raw["plots"][0]["vectors"][0]["real"] = [float("nan")]
        with self.assertRaisesRegex(ValueError, "无效"):
            op_values(raw, ["v(3v3)"])

    @patch("easyboard.sim.find_ngspice", side_effect=AssertionError)
    def test_missing_extension_fails(self, _):
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(self.args + ["--lceda-extension", t, "--out", t]), 1)
            result = json.loads((Path(t) / "sim.json").read_text(encoding="utf-8"))
            self.assertFalse(result["ok"])
            self.assertFalse(result["skipped"])
            self.assertEqual(result["checkCount"], 0)
            self.assertIn("extension.json", result["error"])

    @patch("easyboard.eda.ngspice.default_project_root", return_value=None)
    @patch("easyboard.cli.EdaCli.find")
    def test_panel_requires_a_known_project_root(self, find, _):
        with tempfile.TemporaryDirectory() as t, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main(self.args + ["--lceda-panel", "--out", t]), 3)
            self.assertIn("EASYBOARD_PROJECT_ROOT", err.getvalue())
            self.assertTrue((Path(t) / "sim-panel.cir").exists())
            find.return_value.sessions.assert_not_called()

    @patch("easyboard.sim.find_ngspice", side_effect=AssertionError)
    @patch("easyboard.cli.EdaCli.find")
    def test_panel_submission_has_no_verdict(self, find, _):
        with tempfile.TemporaryDirectory() as t, patch("easyboard.eda.ngspice.default_project_root", return_value=Path(t)):
            cli = find.return_value
            session = MagicMock()
            cli.session.return_value.__enter__.return_value = session
            cli.sessions.return_value = [{"status": "alive", "sessionId": "visible", "headless": False,
                                          "path": str(Path(t) / "demo1/demo1.eprj3")}]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(self.args + ["--lceda-panel", "--out", t]), 0)
            cli.session.assert_called_once_with(reuse_id="visible", headless=False)
            script, message = session.invoke.call_args.args
            self.assertEqual(script, "sch_sim_panel")
            self.assertEqual(message["protocolVersion"], 3)
            self.assertIn(".dc vsrc_j1_5v 5 5 1", message["netlist"])
            self.assertNotIn(".control", message["netlist"])
            self.assertEqual(message["netlist"], (Path(t) / "sim-panel.cir").read_text(encoding="utf-8"))
            self.assertFalse((Path(t) / "sim.json").exists())
            cli.sessions.return_value[0]["headless"] = True
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(self.args + ["--lceda-panel", "--out", t]), 3)
            session.invoke.assert_called_once()
