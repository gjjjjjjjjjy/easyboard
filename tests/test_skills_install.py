import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from easyboard.cli import main
from easyboard.skills_install import SKILLS_DIR, host_dir, install


class DeepSeekHarnessInstallTest(unittest.TestCase):
    def test_user_install_respects_dsh_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            dsh_home = home / "harness data"
            with mock.patch.object(Path, "home", return_value=home), mock.patch.dict(os.environ, {"DSH_HOME": " "}):
                self.assertEqual(host_dir("deepseek-harness"), home / ".dsh" / "skills")
            with mock.patch.dict(os.environ, {"DSH_HOME": str(dsh_home)}), redirect_stdout(io.StringIO()):
                self.assertEqual(main(["skills", "install", "--host", "dsh"]), 0)
            installed = {p.parent.name for p in (dsh_home / "skills").glob("*/SKILL.md")}
            self.assertEqual(installed, {"easyboard", "easyboard-schematic", "easyboard-layout", "easyboard-route",
                                         "easyeda-cli", "easyeda-schematic-review"})

    def test_all_installs_dsh_at_git_root_when_invoked_from_subdirectory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            nested = root / "subdir"
            nested.mkdir()
            (root / ".git").write_text("gitdir: worktree", encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                code = main(["skills", "install", "--host", "all", "--scope", "project",
                             "--project-dir", str(nested), "--no-third-party"])
            self.assertEqual(code, 0)
            self.assertTrue((root / ".dsh" / "skills" / "easyboard" / "SKILL.md").is_file())
            self.assertTrue((nested / ".claude" / "skills" / "easyboard" / "SKILL.md").is_file())
            self.assertTrue((nested / ".agents" / "skills" / "easyboard" / "SKILL.md").is_file())

    def test_force_migrates_existing_symlink_to_an_independent_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            original = home / "shared" / "easyboard"
            shutil.copytree(SKILLS_DIR / "easyboard", original)
            skills = home / ".dsh" / "skills"
            skills.mkdir(parents=True)
            target = skills / "easyboard"
            try:
                target.symlink_to(original, target_is_directory=True)
            except OSError as error:
                self.skipTest(f"symlinks unavailable: {error}")
            self.assertEqual(install(skills, include_third_party=False)[0]["status"], "up-to-date")
            result = install(skills, force=True, include_third_party=False)[0]
            self.assertEqual(result["status"], "replaced")
            self.assertFalse(target.is_symlink())
            self.assertEqual(Path(result["backup"]).readlink(), original)
            self.assertEqual((target / "SKILL.md").read_bytes(), (original / "SKILL.md").read_bytes())
