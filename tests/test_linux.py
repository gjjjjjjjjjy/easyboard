"""Linux 支持：客户端查找（桌面入口 / 常见安装目录 / 可执行位）、XDG 文档目录、
config.json 定位、进程检测、ngspice 与缓存目录提示。用临时目录与 mock，不依赖本机装了客户端。"""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from easyboard import datasheet, sim, skills_install
from easyboard.eda import cli as eda_cli
from easyboard.eda import diagnose


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\necho '{}'\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class DesktopEntryTest(unittest.TestCase):
    def test_exec_line_parsed_and_flatpak_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "lceda-pro.desktop").write_text(
                "[Desktop Entry]\nName=嘉立创EDA\nExec=/opt/apps/lceda-pro/lceda-pro %f\n", encoding="utf-8")
            (base / "easyeda.desktop").write_text(
                "[Desktop Entry]\nExec=flatpak run com.easyeda.EasyEDAPro\n", encoding="utf-8")
            (base / "other.desktop").write_text("[Desktop Entry]\nExec=/usr/bin/firefox %u\n", encoding="utf-8")
            self.assertEqual(eda_cli._linux_desktop_candidates([base]), ["/opt/apps/lceda-pro/lceda-pro"])

    def test_env_prefix_and_quoted_path(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "lceda.desktop").write_text(
                '[Desktop Entry]\nExec=env FOO=1 "/home/u/my apps/lceda-pro" --flag\n', encoding="utf-8")
            self.assertEqual(eda_cli._linux_desktop_candidates([base]), ["/home/u/my apps/lceda-pro"])


class LocateTest(unittest.TestCase):
    def test_common_linux_locations_listed(self):
        with mock.patch.object(eda_cli, "_linux_desktop_candidates", return_value=[]):
            cands = eda_cli._linux_candidates()
        for want in ("/usr/bin/lceda-pro", "/opt/lceda-pro/lceda-pro", "/opt/apps/lceda-pro/lceda-pro",
                     "/usr/lib/lceda-pro/lceda-pro", "/opt/apps/easyeda-pro/easyeda-pro"):
            self.assertIn(want, cands)

    def test_non_executable_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            plain = base / "lceda-pro"
            plain.write_text("not executable", encoding="utf-8")
            real = _exe(base / "real" / "lceda-pro")
            with mock.patch.dict(os.environ, {"EASYBOARD_CLI": str(plain)}), \
                    mock.patch.object(eda_cli.shutil, "which", return_value=None), \
                    mock.patch.object(eda_cli.sys, "platform", "linux"), \
                    mock.patch.object(eda_cli, "_linux_candidates", return_value=[str(real)]):
                self.assertEqual(eda_cli.locate_executable(), str(real))

    def test_not_found_hint_mentions_linux(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(eda_cli.shutil, "which", return_value=None), \
                mock.patch.object(eda_cli.sys, "platform", "linux"), \
                mock.patch.object(eda_cli, "_linux_candidates", return_value=[]):
            with self.assertRaises(eda_cli.EdaError) as cm:
                eda_cli.locate_executable()
            self.assertIn("command -v lceda-pro", str(cm.exception))


class DocumentsDirTest(unittest.TestCase):
    def test_parse_user_dirs_chinese(self):
        text = '# comment\nXDG_DESKTOP_DIR="$HOME/桌面"\nXDG_DOCUMENTS_DIR="$HOME/文档"\n'
        self.assertEqual(eda_cli._parse_user_dirs(text, Path("/home/u")), Path("/home/u/文档"))

    def test_documents_dirs_xdg_first(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / ".config").mkdir()
            (home / ".config" / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/文档"\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(eda_cli.sys, "platform", "linux"), \
                    mock.patch.object(Path, "home", return_value=home):
                dirs = eda_cli._documents_dirs()
            self.assertEqual(dirs[0], home / "文档")
            self.assertIn(home / "Documents", dirs)

    def test_project_root_from_chinese_documents(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            cfg = home / "文档" / "LCEDA-Pro" / "config.json"
            cfg.parent.mkdir(parents=True)
            cfg.write_text(json.dumps({"APP_PROJECT_DIR": [str(home / "文档" / "LCEDA-Pro" / "projects")]}),
                           encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(eda_cli, "_documents_dirs", return_value=[home / "文档", home / "Documents"]):
                self.assertEqual(eda_cli.default_project_root(), home / "文档" / "LCEDA-Pro" / "projects")


class RunningTest(unittest.TestCase):
    def test_proc_scan_matches_argv0_only(self):
        with tempfile.TemporaryDirectory() as d:
            proc = Path(d)
            for pid, cmd in (("111", b"/opt/apps/lceda-pro/lceda-pro\0--type=renderer\0"),
                             ("222", b"python3\0-m\0easyboard\0--cli\0/usr/bin/lceda-pro\0doctor\0")):
                (proc / pid).mkdir()
                (proc / pid / "cmdline").write_bytes(cmd)
            self.assertTrue(diagnose._running_linux("/usr/bin/lceda-pro", proc))
            (proc / "111" / "cmdline").write_bytes(b"/usr/bin/firefox\0")
            self.assertFalse(diagnose._running_linux("/usr/bin/lceda-pro", proc))


class HintAndCacheTest(unittest.TestCase):
    def test_ngspice_hint_linux(self):
        with mock.patch.object(sim.sys, "platform", "linux"):
            hint = sim.ngspice_hint()
        self.assertIn("pacman -S ngspice", hint)
        self.assertIn("apt install ngspice", hint)

    def test_cache_dir_xdg(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": d}), \
                    mock.patch.object(datasheet.sys, "platform", "linux"):
                self.assertEqual(datasheet.cache_dir(), Path(d) / "easyboard" / "datasheets")

    def test_opencode_dir_xdg(self):
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/xdg-config"}), \
                mock.patch.object(skills_install.sys, "platform", "linux"):
            self.assertEqual(skills_install.host_dir("opencode"), Path("/tmp/xdg-config/opencode/skills"))


if __name__ == "__main__":
    unittest.main()
