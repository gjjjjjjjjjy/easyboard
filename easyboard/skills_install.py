"""将随包的 Agent Skill 安装到宿主的发现目录。

| 宿主             | 用户级                         | 项目级            |
| claude-code      | ~/.claude/skills                | .claude/skills    |
| codex            | ~/.agents/skills                | .agents/skills    |
| opencode         | ~/.config/opencode/skills（Linux 尊重 XDG_CONFIG_HOME） | .opencode/skills |
| deepseek-harness | DSH_HOME/skills 或 ~/.dsh/skills | .dsh/skills       |

OpenCode 读取 Claude Code 和 Codex 的目录。--host all 也安装到 DeepSeek Harness 的原生目录。
现有目录内容一致时复用。--force 会先备份不同内容的目录或旧符号链接，再安装。
"""
from __future__ import annotations

import filecmp
import os
import re
import sys
import shutil
from datetime import datetime
from pathlib import Path

SKILLS_DIR = Path(__file__).with_name("skills")
HOST_DIRS = {  # 宿主: (用户级相对 HOME, 项目级相对工程目录)
    "claude-code": (".claude/skills", ".claude/skills"),
    "codex": (".agents/skills", ".agents/skills"),
    "opencode": (".config/opencode/skills", ".opencode/skills"),
    "deepseek-harness": (".dsh/skills", ".dsh/skills"),
}
ALL_HOSTS = ("claude-code", "codex", "deepseek-harness")  # OpenCode 读取 Claude Code 和 Codex 的目录
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def host_dir(host: str, scope: str = "user", project_dir: Path | None = None) -> Path:
    if host == "dsh":
        host = "deepseek-harness"
    user_rel, proj_rel = HOST_DIRS[host]
    if scope == "project":
        root = project_dir if project_dir is not None else Path.cwd()
        if host == "deepseek-harness":
            # Harness 从最近的 Git 根发现项目 Skill，worktree 的 .git 也可能是文件。
            root = root.resolve()
            for parent in (root, *root.parents):
                if (parent / ".git").exists():
                    return parent / proj_rel
        return root / proj_rel
    if host == "deepseek-harness":
        dsh_home = os.environ.get("DSH_HOME", "")
        if dsh_home.strip():
            return Path(os.path.abspath(Path(dsh_home).expanduser())) / "skills"
    if host == "opencode" and sys.platform.startswith("linux") and os.environ.get("XDG_CONFIG_HOME"):
        return Path(os.environ["XDG_CONFIG_HOME"]).expanduser() / "opencode" / "skills"
    return Path.home() / user_rel


def read_frontmatter(skill_md: Path) -> dict:
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return {}
    fm = m[1]
    out = {}
    name = re.search(r"^name:\s*(\S+)\s*$", fm, re.M)
    if name:
        out["name"] = name[1].strip("'\"")
    d = re.search(r"^description:\s*(>[-+]?|\|[-+]?)?[ \t]*(.*?)(?=^[A-Za-z][\w-]*:|\Z)", fm, re.M | re.S)
    if d:
        out["description"] = " ".join(d[2].split()).strip("'\"")
    return out


def validate(skill_dir: Path) -> list[str]:
    """按 Agent Skills 通用约定检查。返回问题列表（空表示通过）。"""
    problems = []
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        return ["缺少 SKILL.md（文件名需全大写）"]
    fm = read_frontmatter(md)
    name, desc = fm.get("name", ""), fm.get("description", "")
    if not name:
        problems.append("前言缺少 name")
    elif not NAME_RE.match(name) or len(name) > 64:
        problems.append(f"name「{name}」应为 1–64 位小写字母、数字、中划线")
    elif name != skill_dir.name:
        problems.append(f"name「{name}」与目录名「{skill_dir.name}」不一致")
    if not desc:
        problems.append("前言缺少 description")
    elif len(desc) > 1024:
        problems.append(f"description 长 {len(desc)} 字符，超过 1024")
    return problems


def bundled(include_third_party: bool = True) -> list[dict]:
    dirs = [SKILLS_DIR / name for name in ("easyboard", "easyboard-schematic", "easyboard-layout", "easyboard-route")]
    if include_third_party:
        dirs += sorted(d for d in (SKILLS_DIR / "third_party").iterdir() if (d / "SKILL.md").exists())
    return [{"name": read_frontmatter(d / "SKILL.md").get("name", d.name), "source": d,
             "thirdParty": d.parent.name == "third_party", "problems": validate(d)} for d in dirs]


def _same(src: Path, dst: Path) -> bool:
    """bundle 中的每个文件在目标目录都存在且内容相同（目标多出的文件如 .git 不影响判断）。"""
    for f in src.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store":
            g = dst / f.relative_to(src)
            if not g.is_file() or not filecmp.cmp(f, g, shallow=False):
                return False
    return True


def install(dest: Path, force: bool = False, include_third_party: bool = True, dry_run: bool = False) -> list[dict]:
    results = []
    for s in bundled(include_third_party):
        target = dest / s["name"]
        r = {"name": s["name"], "target": str(target), "thirdParty": s["thirdParty"]}
        if s["problems"]:
            r["status"] = "skipped: 格式问题 " + "；".join(s["problems"])
        elif target.is_symlink() or target.exists():
            replace_link = force and target.is_symlink()
            if not replace_link and _same(s["source"], target):
                r["status"] = "up-to-date"
            elif not force:
                r["status"] = "skipped: 已存在且内容不同（加 --force 先备份再覆盖）"
            else:
                backup = dest / ".easyboard-backup" / f"{s['name']}-{datetime.now():%Y%m%d-%H%M%S}"
                r["status"], r["backup"] = "replaced", str(backup)
                if not dry_run:
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(target), str(backup))
                    shutil.copytree(s["source"], target, ignore=IGNORE)
        else:
            r["status"] = "installed"
            if not dry_run:
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copytree(s["source"], target, ignore=IGNORE)
        if dry_run:
            r["status"] = "dry-run: " + r["status"]
        results.append(r)
    return results
