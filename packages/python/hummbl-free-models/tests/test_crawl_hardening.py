"""Security and durability regression tests for hummbl_free_models.crawl."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import patch

from hummbl_free_models import crawl


def test_fetch_json_blocks_non_http_schemes() -> None:
    bad_urls = (
        "file:///etc/passwd",
        "ftp://example.com/models",
        "data:application/json,{}",
    )
    with patch("urllib.request.urlopen") as mock_open:
        for bad_url in bad_urls:
            res = crawl.fetch_json(bad_url)
            assert "_error" in res
            assert "Unsupported URL scheme" in res["_error"]
        mock_open.assert_not_called()


def test_fetch_json_rejects_oversized_response() -> None:
    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    oversized = _FakeResp(b"{" + b" " * (crawl.MAX_RESPONSE_BYTES + 10) + b"}")
    with patch("urllib.request.build_opener") as build_opener:
        build_opener.return_value.open.return_value = oversized
        res = crawl.fetch_json("https://api.example.com/v1/models")
    assert "_error" in res
    assert "exceeds" in res["_error"]


def test_save_registry_uses_atomic_fsync(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(crawl, "REGISTRY_DIR", tmp_path)
    with patch("hummbl_free_models.crawl.os.fsync") as mock_fsync:
        crawl.save_registry([{"id": "m1"}])
        assert mock_fsync.call_count == 2
    assert (tmp_path / "registry.json").exists()
    assert (tmp_path / "registry.ts").exists()


def test_crawl_provider_does_not_print_error_details(capsys, monkeypatch) -> None:
    canary = "password=canary-not-a-real-secret"
    monkeypatch.setattr(crawl, "fetch_json", lambda *_args, **_kwargs: {"_error": canary})
    provider = {
        "id": "example",
        "models_endpoint": "https://example.invalid/models",
        "api_key_env": "EXAMPLE_API_KEY",
        "free_tier": {"type": "permanent"},
    }

    verified, discovered, error = crawl.crawl_provider(provider, [])

    assert (verified, discovered, error) == ([], [], canary)
    output = capsys.readouterr().out
    assert "FAIL:" in output
    assert canary not in output
