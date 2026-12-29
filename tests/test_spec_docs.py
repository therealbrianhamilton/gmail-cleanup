import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = (ROOT / "SPEC.md").read_text(encoding="utf-8")


class SpecTest(unittest.TestCase):
    def test_requirement_ids_are_unique(self):
        ids = re.findall(r"^\| ([A-Z]+-\d+) \|", SPEC, re.MULTILINE)
        self.assertEqual(len(ids), len(set(ids)))

    def test_cited_tests_exist(self):
        code = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
        for name in re.findall(r"`(test_[a-z_]+)`", SPEC):
            self.assertIn(f"def {name}(", code)

    def test_relative_links_resolve(self):
        for doc in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md")]:
            for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", doc.read_text(encoding="utf-8")):
                self.assertTrue((doc.parent / target).exists(), f"{doc.name}: {target}")

    def test_section_links_resolve(self):
        for doc in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md")]:
            for target, anchor in re.findall(r"\]\((?!https?:)([^)#]*)#([^)]+)\)", doc.read_text(encoding="utf-8")):
                page = (doc.parent / target) if target else doc
                headings = re.findall(r"^#+ (.+)$", page.read_text(encoding="utf-8"), re.MULTILINE)
                slugs = [re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings]
                self.assertIn(anchor, slugs, f"{doc.name}: {anchor}")

    def test_private_files_are_ignored(self):
        ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for name in ("data/", "config.toml"):
            self.assertIn(name, ignored)


if __name__ == "__main__":
    unittest.main()
