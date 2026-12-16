"""原生工程逐网量测，保留多端与换孔证据。"""
import json
import math
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile

from easyboard.skills.easyboard.scripts.native_bus import length_mm, measure, report, select


class NativeBusTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.epcb2"

    def board(self, x):
        rows = []

        def put(kind, value, key):
            body = json.dumps(value) if value is not None else ""
            rows.append(json.dumps(dict(type=kind, id=key)) + "|" * 2 + body + "|")

        put("DOCHEAD", dict(docType="PCB", uuid="a"), 0)
        for i in (15, 16, 17, 18):
            put("LAYER", dict(layerId=i, layerType="SIGNAL", use=True), i)
        for n in ("P", "N"):
            for j in (1, 2):
                put("PAD_NET", dict(padNet=n), n+str(j))
        put("LINE", dict(netName="P", layerId=2, startX=0, startY=0, endX=100, endY=0), 1)
        put("ARC", dict(netName="N", layerId=16, startX=0, startY=0, endX=100, endY=0, angle=-180), 2)
        put("VIA", dict(netName="P", centerX=1, centerY=1), 3)
        put("VIA", None, 3)
        put("VIA", dict(netName="N", centerX=x, centerY=2), 4)
        self.path.write_text("\n".join(rows))
        return measure(self.path)

    def test_arc_layers_and_moved_via(self):
        old, new = self.board(2), self.board(3)
        self.assertAlmostEqual(old["N"][0][3], math.pi * 1.27)
        self.assertEqual(old["P"][0], {6: 2.54})
        self.assertFalse(old["P"][1])
        lines = list(report([old, new], ["*"]))
        self.assertEqual(sum("孔位新增 1 移除 1" in l for l in lines), 1)
        self.assertEqual(sum("组内平面总长极差" in l for l in lines), 2)

    def test_archive(self):
        board = self.board(1)
        project = self.path.with_suffix(".epro2")
        with ZipFile(project, "w") as archive:
            archive.write(self.path, "main.epru")
        self.assertEqual(measure(project), board)

    def test_branch_and_missing_copper(self):
        board = self.board(1)
        tracks, vias, _, _ = board["N"]
        for count, poured in [(3, False), (2, True)]:
            board["N"] = tracks, vias, count, poured
            self.assertFalse(any("极差" in s for s in report([board], ["P","N"])))
        tracks.clear()
        with self.assertRaisesRegex(ValueError, "缺少直线"):
            list(report([board], ["*"]))

    def test_wrong_interface(self):
        board = self.board(1)
        with self.assertRaises(ValueError):
            select(board, ["P", "MISSING"])
        board2 = dict(board, AUX=board["P"])
        with self.assertRaisesRegex(ValueError, "网名不同"):
            list(report([board, board2], ["*"]))
        with self.assertRaisesRegex(ValueError, "圆心角"):
            length_mm(dict(startX=0,startY=0,endX=1,endY=1,angle=0), True)
