"""Tests for the Apache License text check in check_license_consistency.py."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_license_consistency as check

OFFICIAL = (check.REPO_ROOT / "LICENSE-APACHE").read_text(encoding="utf-8")


class ApacheTermsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_the_official_terms_pass_with_other_line_breaks(self) -> None:
        self.write("LICENSE-APACHE", OFFICIAL.replace("\n", "\n\n   "))
        self.assertEqual(check.check_apache_terms(self.root), [])

    def test_one_changed_word_fails(self) -> None:
        changed = OFFICIAL.replace("contributory", "indirect", 1)
        self.assertNotEqual(changed, OFFICIAL)
        self.write("pkg/LICENSE-APACHE", changed)
        self.assertEqual(
            check.check_apache_terms(self.root),
            ["pkg/LICENSE-APACHE: the terms differ from the official Apache License 2.0"],
        )

    def test_missing_terms_fail_only_for_the_apache_file(self) -> None:
        self.write("LICENSE", "MIT License or Apache License, your choice\n")
        self.write("LICENSE-APACHE", "See elsewhere\n")
        self.assertEqual(
            check.check_apache_terms(self.root),
            ["LICENSE-APACHE: the Apache License 2.0 terms are missing"],
        )

    def test_text_added_after_the_terms_fails(self) -> None:
        self.write("LICENSE-APACHE", OFFICIAL + "\nADDITIONAL RESTRICTION: no commercial use\n")
        self.assertEqual(
            check.check_apache_terms(self.root),
            ["LICENSE-APACHE: unexpected text after the Apache License 2.0 terms"],
        )

    def test_another_copyright_holder_fails(self) -> None:
        self.write("LICENSE-APACHE", OFFICIAL.replace("Reuben Bowlby", "Someone Else"))
        self.assertEqual(
            check.check_apache_terms(self.root),
            ["LICENSE-APACHE: unexpected text after the Apache License 2.0 terms"],
        )

    def test_a_changed_copy_under_another_name_fails(self) -> None:
        self.write("COPYING", OFFICIAL.replace("contributory", "indirect", 1))
        self.assertEqual(
            check.check_apache_terms(self.root),
            ["COPYING: the terms differ from the official Apache License 2.0"],
        )

    def test_this_repository_passes(self) -> None:
        self.assertEqual(check.check_apache_terms(check.REPO_ROOT), [])


if __name__ == "__main__":
    unittest.main()
