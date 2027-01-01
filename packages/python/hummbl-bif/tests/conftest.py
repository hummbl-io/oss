"""Test configuration for BIF test suite."""

import sys
from pathlib import Path

# Make bif_server importable from repo root
sys.path.insert(0, str(Path(__file__).parent.parent))

import bif_server
import pytest


@pytest.fixture(autouse=True)
def isolated_sessions(tmp_path, monkeypatch):
    """Redirect SESSIONS_DIR to a temp directory for each test."""
    monkeypatch.setattr(bif_server, "SESSIONS_DIR", tmp_path / "bif-sessions")
    (tmp_path / "bif-sessions").mkdir()
