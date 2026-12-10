import os
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile, ZIP_STORED

from easyboard.pipeline import schematic_check
from easyboard.eda.cli import EdaError


class SchematicExport(unittest.TestCase):
    def test_multiple_pages_over_cli_limit(self):
        class Session:
            def invoke(self, command, a, timeout):
                src = Path(a["imagePath"])
                with ZipFile(src, "w", ZIP_STORED) as z:
                    for n in (1, 2):
                        z.writestr(f"Sheets/P{n}.png", b"\x89PNG\r\n\x1a\n" + bytes(4 * 1024 * 1024))
                return {"image": {"size": src.stat().st_size}, "netlistText":"{}"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            r = schematic_check(Session(), out, "p", "example")
            self.assertEqual([Path(n).name for n in r["imageFiles"]], ["P1.png", "P2.png"])
            self.assertEqual([p.name for p in out.iterdir()], ["schematic_png"])

    def test_single_png_and_incomplete_transfer(self):
        class Session:
            expected = 11
            def invoke(self, command, a, timeout):
                Path(a["imagePath"]).write_bytes(b"\x89PNG\r\n\x1a\nabc")
                return {"image":{"size":self.expected}}
        with tempfile.TemporaryDirectory() as tmp:
            s=Session(); p=Path(tmp)
            self.assertEqual(schematic_check(s,p,"p","one")["imageFiles"], [str(p/"schematic.png")])
            s.expected=15
            with self.assertRaises(EdaError):
                schematic_check(s,p,"p","bad")
