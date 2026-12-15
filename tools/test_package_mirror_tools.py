"""Regression tests for mirror comparison and preflight."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_package_mirror_drift as drift
import sync_package as sync


class MirrorDriftTests(unittest.TestCase):
    def test_file_roots_and_missing_paths_are_not_silently_clean(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "source", root / "target"
            source.mkdir()
            target.mkdir()
            entry = {"oss_path": "packages/example", "code_paths": ["LICENSE"]}
            self.assertEqual(drift.diff_code_paths(source, target, entry, []),
                             ["missing-in-canonical: LICENSE"])
            (source / "LICENSE").write_text("source")
            self.assertEqual(drift.diff_code_paths(source, target, entry, []),
                             ["missing-in-oss: LICENSE"])
            (target / "LICENSE").write_text("different")
            self.assertEqual(drift.diff_code_paths(source, target, entry, []),
                             ["differs: LICENSE"])
            (target / "LICENSE").write_text("source")
            self.assertEqual(drift.diff_code_paths(source, target, entry, []), [])

    def test_directory_content_still_detects_extra_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "source", root / "target"
            (source / "pkg").mkdir(parents=True)
            (target / "pkg").mkdir(parents=True)
            (target / "pkg" / "extra.py").write_text("extra")
            entry = {"oss_path": "packages/example", "code_paths": ["pkg"]}
            self.assertEqual(drift.diff_code_paths(source, target, entry, []),
                             ["oss-only: packages/example/pkg/extra.py"])


class MirrorSyncTests(unittest.TestCase):
    def test_map_update_handles_quoted_names_and_preserves_other_entries(self):
        original = ('mirrors:\n  - dist_name: "@hummbl/mcp-server"\n'
                    '    last_synced_commit: "old"  # keep\n'
                    '  - dist_name: another\n    last_synced_commit: "untouched"\n')
        updated = sync._updated_map_text(original, "@hummbl/mcp-server", "abc123")
        self.assertIn('last_synced_commit: "abc123"  # keep', updated)
        self.assertIn('last_synced_commit: "untouched"', updated)
        with self.assertRaises(ValueError):
            sync._updated_map_text(original, "missing", "abc123")

    def test_blocked_entry_is_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mapping = root / "map.yaml"
            mapping.write_text('mirrors:\n  - dist_name: example\n    status: blocked\n')
            with patch.object(sync, "mirror_path", side_effect=AssertionError("copy attempted")):
                self.assertEqual(sync.main(["--dist", "example", "--src", str(root),
                                            "--map", str(mapping)]), 2)

    def test_invalid_canonical_checkout_is_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mapping = root / "map.yaml"
            mapping.write_text('mirrors:\n  - dist_name: example\n    status: mirrored\n'
                               '    oss_path: packages/example\n    code_paths: [source.py]\n'
                               '    last_synced_commit: ""\n')
            (root / "source.py").write_text("source")
            with patch.object(sync, "mirror_path", side_effect=AssertionError("copy attempted")):
                self.assertEqual(sync.main(["--dist", "example", "--src", str(root),
                                            "--map", str(mapping), "--update-map"]), 2)

    def test_blocked_entry_can_be_inspected_with_dry_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mapping = root / "map.yaml"
            mapping.write_text('mirrors:\n  - dist_name: example\n    status: blocked\n'
                               '    oss_path: packages/example\n    code_paths: [source.py]\n')
            (root / "source.py").write_text("source")
            with patch.object(sync, "REPO_ROOT", root):
                self.assertEqual(sync.main(["--dist", "example", "--src", str(root),
                                            "--map", str(mapping), "--dry-run"]), 0)
            self.assertFalse((root / "packages").exists())

    def test_unapproved_revision_is_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mapping = root / "map.yaml"
            mapping.write_text('mirrors:\n  - dist_name: example\n    status: mirrored\n'
                               '    oss_path: packages/example\n    code_paths: [source.py]\n'
                               f'    approved_source_commit: "{"a" * 40}"\n')
            (root / "source.py").write_text("source")
            with patch.object(sync, "_canonical_sha", return_value="b" * 40), \
                 patch.object(sync, "mirror_path", side_effect=AssertionError("copy attempted")):
                self.assertEqual(sync.main(["--dist", "example", "--src", str(root),
                                            "--map", str(mapping)]), 2)

    def test_reviewed_revision_can_be_copied(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, destination = root / "source", root / "oss"
            source.mkdir()
            destination.mkdir()
            mapping = root / "map.yaml"
            mapping.write_text('mirrors:\n  - dist_name: example\n    status: mirrored\n'
                               '    oss_path: packages/example\n    code_paths: [source.py]\n'
                               f'    approved_source_commit: "{"a" * 40}"\n')
            (source / "source.py").write_text("reviewed")
            with patch.object(sync, "_canonical_sha", return_value="a" * 40), \
                 patch.object(sync, "REPO_ROOT", destination):
                self.assertEqual(sync.main(["--dist", "example", "--src", str(source),
                                            "--map", str(mapping)]), 0)
            self.assertEqual((destination / "packages/example/source.py").read_text(), "reviewed")


if __name__ == "__main__":
    unittest.main()
