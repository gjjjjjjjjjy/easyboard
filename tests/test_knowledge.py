"""内置资料自检：Skill 与知识库里的相对链接都能打开，条目编号引用都有定义，每份知识文件都登记在索引里。"""
import re
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "easyboard" / "skills" / "easyboard"
HW = SKILL / "references" / "hardware"
LINK = re.compile(r"\]\(([^)\s]+)\)")
HEAD = re.compile(r"^##\s+([A-Z]{2,4}-\d{2})\b", re.M)
ROW = re.compile(r"^\|\s*([A-Z]{2,4}-\d{2})\s*\|", re.M)
LABEL = re.compile(r"【(公式|手册|标准|经验|未核实)")


def docs():
    return sorted(SKILL.rglob("*.md"))


def defined() -> dict[str, Path]:
    out = {}
    for p in sorted(HW.glob("*.md")):
        text = p.read_text(encoding="utf-8")
        for m in list(HEAD.finditer(text)) + list(ROW.finditer(text)):
            out.setdefault(m.group(1), p)
    return out


class KnowledgeBase(unittest.TestCase):
    def test_relative_links_resolve(self):
        bad = []
        for p in docs():
            for target in LINK.findall(p.read_text(encoding="utf-8")):
                if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                    continue
                if not (p.parent / target.split("#")[0]).exists():
                    bad.append(f"{p.relative_to(SKILL)} → {target}")
        self.assertEqual(bad, [])

    def test_entry_ids_unique(self):
        seen, dup = {}, []
        for p in sorted(HW.glob("*.md")):
            for m in HEAD.finditer(p.read_text(encoding="utf-8")):
                if m.group(1) in seen:
                    dup.append(f"{m.group(1)}：{seen[m.group(1)].name} 与 {p.name}")
                seen[m.group(1)] = p
        self.assertEqual(dup, [])

    def test_references_point_to_defined_entries(self):
        ids = defined()
        prefixes = sorted({k.split("-")[0] for k in ids})
        ref = re.compile(r"\b(?:%s)-\d{2}\b" % "|".join(prefixes))
        missing = []
        for p in docs():
            for m in ref.finditer(p.read_text(encoding="utf-8")):
                if m.group(0) not in ids:
                    missing.append(f"{p.relative_to(SKILL)}：{m.group(0)}")
        self.assertEqual(sorted(set(missing)), [])

    def test_every_file_indexed(self):
        index = (HW / "index.md").read_text(encoding="utf-8")
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("references/hardware/index.md", LINK.findall(skill))
        indexed = {link.split("#")[0] for link in LINK.findall(index)}
        for p in HW.glob("*.md"):
            if p.name == "index.md":
                continue
            self.assertIn(p.name, indexed, f"从 SKILL.md 经硬件索引找不到 {p.name}")

    def test_entries_carry_basis_labels(self):
        """每个条目至少有一处依据标注，便于区分公式、手册、标准、经验与未核实。"""
        bare = []
        for p in sorted(HW.glob("*.md")):
            parts = re.split(r"^##\s+", p.read_text(encoding="utf-8"), flags=re.M)
            for body in parts[1:]:
                head = body.splitlines()[0]
                if re.match(r"[A-Z]{2,4}-\d{2}\b", head) and not LABEL.search(body):
                    bare.append(f"{p.name}：{head}")
        self.assertEqual(bare, [])


if __name__ == "__main__":
    unittest.main()
