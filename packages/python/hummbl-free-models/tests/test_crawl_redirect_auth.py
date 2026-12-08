"""Regression tests for _SafeRedirectHandler stripping Authorization across origins (P2 follow-up to #587)."""

from __future__ import annotations

import urllib.request

from hummbl_free_models.crawl import _SafeRedirectHandler


def test_redirect_handler_strips_authorization_on_cross_host_or_scheme_redirect() -> None:
    handler = _SafeRedirectHandler()
    orig = urllib.request.Request("https://api.provider.example/v1/models")
    orig.add_header("Authorization", "Bearer secret-key-123")
    orig.add_header("Accept", "application/json")

    # Cross-host redirect must strip Authorization
    cross_host = handler.redirect_request(
        orig, None, 302, "Found", {}, "https://evil.other.example/steal"
    )
    assert cross_host is not None
    assert cross_host.get_header("Authorization") is None
    assert cross_host.get_header("Accept") == "application/json"

    # Scheme downgrade (https -> http on same host) must strip Authorization
    downgrade = handler.redirect_request(
        orig, None, 302, "Found", {}, "http://api.provider.example/v1/models"
    )
    assert downgrade is not None
    assert downgrade.get_header("Authorization") is None

    # Same-origin redirect keeps Authorization
    same_origin = handler.redirect_request(
        orig, None, 302, "Found", {}, "https://api.provider.example/v2/models"
    )
    assert same_origin is not None
    assert same_origin.get_header("Authorization") == "Bearer secret-key-123"
