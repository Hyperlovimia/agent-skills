"""Check that every guide is discoverable in a standalone writing-style install."""

from pathlib import Path
import re
import unittest


class WritingStyleTests(unittest.TestCase):
    def test_guide_index_matches_packaged_files(self) -> None:
        skill = Path(__file__).resolve().parents[1] / "writing-style"
        entry = (skill / "SKILL.md").read_text(encoding="utf-8")
        links = re.findall(r"\[([^\]]+)\]\((references/[^)]+\.md)\)", entry)
        guides = list((skill / "references").rglob("*.md"))

        # A working link alone cannot catch a leftover copy or an unlisted guide.
        self.assertCountEqual(
            links, [(path.stem, path.relative_to(skill).as_posix()) for path in guides]
        )
        for category in ("writing", "documents"):
            self.assertTrue(any(path.parent == skill / "references" / category for path in guides))
