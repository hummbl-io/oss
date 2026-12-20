"""Offline release checks. All service calls and attestation checks are simulated."""

import hashlib
import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import verify_pypi_release as verifier

TAG = "python/demo-pkg/v1.2.3"
COMMIT = "b" * 40
WHEEL = "demo_pkg-1.2.3-py3-none-any.whl"
SDIST = "demo_pkg-1.2.3.tar.gz"


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.assets = []
        self.files = []
        self.release = {"tag_name": TAG, "draft": False, "prerelease": False, "assets": self.assets}
        self.metadata = {"info": {"name": "demo-pkg", "version": "1.2.3"}, "urls": self.files}
        for name in (WHEEL, SDIST):
            digest = hashlib.sha256(name.encode()).hexdigest()
            self.assets.append({"name": name, "state": "uploaded", "digest": "sha256:" + digest})
            self.files.append(
                {
                    "filename": name,
                    "digests": {"sha256": digest},
                    "yanked": False,
                    "url": f"https://files.pythonhosted.org/packages/12/ab/cd/{name}",
                }
            )
        self.github = self.enterContext(patch.object(verifier, "github"))
        self.github.side_effect = [self.release, {"sha": COMMIT}]
        self.download = self.enterContext(patch.object(verifier, "download"))
        self.download.side_effect = self.fetch
        self.attest = self.enterContext(patch.object(subprocess, "run"))

    def fetch(self, host, path, limit):
        if host == "pypi.org":
            self.assertEqual(path, "/pypi/demo-pkg/1.2.3/json")
            return json.dumps(self.metadata).encode()
        self.assertEqual(host, "files.pythonhosted.org")
        return path.split("/")[-1].encode()

    def verify(self):
        return verifier.verify("demo-pkg", "1.2.3")

    def test_both_files_bound_to_workflow_and_exact_tag_commit(self):
        result = self.verify()
        self.assertEqual([f["filename"] for f in result["verified"]], [WHEEL, SDIST])
        self.assertEqual(self.attest.call_count, 2)
        for call in self.attest.call_args_list:
            cmd = call.args[0]
            self.assertTrue(call.kwargs["check"])
            self.assertEqual(cmd[:3], ["gh", "attestation", "verify"])
            self.assertEqual(cmd[cmd.index("--repo") + 1], "hummbl-io/oss")
            self.assertEqual(cmd[cmd.index("--source-ref") + 1], "refs/tags/" + TAG)
            self.assertEqual(cmd[cmd.index("--source-digest") + 1], COMMIT)
            self.assertEqual(cmd[cmd.index("--signer-workflow") + 1], verifier.WORKFLOW)
            self.assertFalse(Path(cmd[3]).exists())

    def test_invalid_inputs_do_not_contact_services(self):
        for name, version in [("../demo", "1.2.3"), ("demo", "latest")]:
            with self.assertRaises(ValueError):
                verifier.verify(name, version)
        self.github.assert_not_called()
        self.download.assert_not_called()

    def test_wrong_tag_or_unpublished_release(self):
        for fields in [{"tag_name": "other"}, {"draft": True}, {"prerelease": True}]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                verifier.release_files("demo-pkg", "1.2.3", TAG, self.release | fields, self.metadata)

    def test_requires_exact_distribution_set_on_both_services(self):
        for collection in (self.files, self.assets):
            original = collection.copy()
            for replacement in ([], original[:1], [original[0]] * 2, original + original):
                collection[:] = replacement
                with self.assertRaises(ValueError):
                    verifier.release_files("demo-pkg", "1.2.3", TAG, self.release, self.metadata)
            collection[:] = original

    def test_metadata_disagreement_stops_before_file_download(self):
        self.assets[1]["digest"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify()
        self.assertEqual(self.download.call_count, 1)

    def test_pypi_identity_must_match(self):
        for change in [{"name": "other"}, {"version": "1.2.4"}]:
            metadata = self.metadata | {"info": self.metadata["info"] | change}
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "identity"):
                verifier.release_files("demo-pkg", "1.2.3", TAG, self.release, metadata)

    def test_incomplete_github_upload(self):
        self.assets[0]["state"] = "starter"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify()

    def test_yanked_file(self):
        self.files[0]["yanked"] = True
        with self.assertRaisesRegex(ValueError, "yanked"):
            self.verify()

    def test_unexpected_file_origin(self):
        self.files[0]["url"] = "https://example.invalid/" + WHEEL
        with self.assertRaisesRegex(ValueError, "URL"):
            self.verify()
        self.assertEqual(self.download.call_count, 1)

    def test_wrong_bytes_never_reach_attestation(self):
        self.download.side_effect = [json.dumps(self.metadata).encode(), b"different"]
        with self.assertRaisesRegex(ValueError, "Downloaded bytes"):
            self.verify()
        self.attest.assert_not_called()

    def test_failed_second_attestation_emits_no_success_and_removes_downloads(self):
        self.attest.side_effect = [None, subprocess.CalledProcessError(1, "gh")]
        with (
            patch("sys.argv", ["verify", "demo-pkg", "1.2.3"]),
            patch("sys.stderr", io.StringIO()),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(verifier.main(), 1)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(self.attest.call_count, 2)
        for call in self.attest.call_args_list:
            self.assertFalse(Path(call.args[0][3]).exists())


class DownloadTests(unittest.TestCase):
    def test_redirects_empty_and_oversize_responses_are_rejected(self):
        for status, payload in [(302, b"x"), (200, b""), (200, b"12345")]:
            with (
                self.subTest(status=status, payload=payload),
                patch("http.client.HTTPSConnection") as cls,
            ):
                conn = cls.return_value
                response = conn.getresponse.return_value
                response.status = status
                response.read.return_value = payload
                with self.assertRaises(ValueError):
                    verifier.download("pypi.org", "/fixture", 4)
                conn.close.assert_called_once()
                conn.request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
