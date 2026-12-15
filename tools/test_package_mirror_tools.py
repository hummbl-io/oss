"""Regression tests for mirror comparison and preflight."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import check_package_mirror_drift as drift
import check_release_scope as scope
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

    def test_active_scope_missing_directory_is_a_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            failures, warnings = [], []
            scope._check_scope({"dist_name": "missing", "status": "scoped"},
                               Path(directory), failures, warnings)
            self.assertEqual(len(failures), 1)
            self.assertEqual(warnings, [])
            failures.clear()
            scope._check_scope({"dist_name": "missing", "status": "blocked"},
                               Path(directory), failures, warnings)
            self.assertEqual(failures, [])


class MirrorSyncTests(unittest.TestCase):
    def test_source_tree_checks_bytes_even_when_git_hides_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            def git(*args, input=None):
                return subprocess.run(["git", "-C", str(root), *args], input=input,
                                      capture_output=True, text=True, check=True).stdout.strip()
            git("init", "-q")
            (root / "pkg").mkdir()
            (root / "pkg" / "source.py").write_bytes(b"reviewed\n")
            (root / ".gitignore").write_text("__pycache__/\n")
            git("add", ".gitignore", "pkg/source.py")
            tree = git("write-tree")
            env = dict(os.environ, GIT_AUTHOR_NAME="test", GIT_AUTHOR_EMAIL="test@example.invalid",
                       GIT_COMMITTER_NAME="test", GIT_COMMITTER_EMAIL="test@example.invalid")
            commit = subprocess.run(["git", "-C", str(root), "commit-tree", tree],
                                    input="fixture\n", capture_output=True, text=True,
                                    check=True, env=env).stdout.strip()
            git("update-ref", "HEAD", commit)
            cache = root / "pkg" / "__pycache__"
            cache.mkdir()
            (cache / "ignored.pyc").write_bytes(b"ignored")
            self.assertEqual(sync._canonical_sha(root, None, ["pkg"], ["__pycache__"]), commit)
            for flag in ("--assume-unchanged", "--skip-worktree"):
                git("update-index", flag, "pkg/source.py")
                (root / "pkg" / "source.py").write_bytes(b"unreviewed\n")
                with self.assertRaisesRegex(ValueError, "differs from approved tree"):
                    sync._canonical_sha(root, None, ["pkg"], ["__pycache__"])
                with patch.object(sync, "REPO_ROOT", root):
                    sync._copy_if_changed(root / "pkg" / "source.py", root / "target.py",
                                          False, root, commit)
                self.assertEqual((root / "target.py").read_bytes(), b"reviewed\n")
                (root / "pkg" / "source.py").write_bytes(b"reviewed\n")
                git("update-index", "--no-" + flag[2:], "pkg/source.py")

    def test_destination_link_is_rejected_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            target = root / "outside.txt"
            target.write_text("unchanged")
            destination = root / "packages" / "example"
            destination.mkdir(parents=True)
            try:
                (destination / "source.py").symlink_to(target)
            except OSError:
                self.skipTest("symbolic links unavailable")
            with patch.object(sync, "REPO_ROOT", root):
                with self.assertRaisesRegex(ValueError, "symbolic link"):
                    sync._validate_destination(destination, ["source.py"])
            self.assertEqual(target.read_text(), "unchanged")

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
                 patch.object(sync.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"reviewed")), \
                 patch.object(sync, "REPO_ROOT", destination):
                self.assertEqual(sync.main(["--dist", "example", "--src", str(source),
                                            "--map", str(mapping)]), 0)
            self.assertEqual((destination / "packages/example/source.py").read_text(), "reviewed")


if __name__ == "__main__":
    unittest.main()
