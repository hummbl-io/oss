"""Tests for the secret scanner module."""

from hummbl_sast.secret_scan import scan_directory, scan_file


def test_aws_access_key_detection(tmp_path):
    """AWS Access Key ID should be detected."""
    f = tmp_path / "test.py"
    f.write_text('aws_key = "AKIAIOSFODNN7EXAMPLE"')
    findings = scan_file(f)
    assert any(r.rule_id == "SEC002" and r.severity == "HIGH" for r in findings)


def test_github_token_detection(tmp_path):
    """GitHub token should be detected."""
    f = tmp_path / "test.py"
    f.write_text('token = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"')
    findings = scan_file(f)
    assert any(r.rule_id == "SEC004" and r.severity == "HIGH" for r in findings)


def test_private_key_detection(tmp_path):
    """PEM private key should be detected."""
    f = tmp_path / "test.py"
    f.write_text("key = '''-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA...\n-----END RSA PRIVATE KEY-----'''")
    findings = scan_file(f)
    assert any(r.rule_id == "SEC001" and r.severity == "HIGH" for r in findings)


def test_openai_key_detection(tmp_path):
    """OpenAI API key should be detected."""
    f = tmp_path / "test.py"
    # Built at runtime: matches SEC012 shape but leaves no literal for
    # upstream secret scanners to flag as a live OpenAI key.
    dummy_key = "sk-" + "proj-" + "x" * 48
    f.write_text(f'api_key = "{dummy_key}"')
    findings = scan_file(f)
    assert any(r.rule_id == "SEC012" and r.severity == "HIGH" for r in findings)


def test_database_connection_string_detection(tmp_path):
    """Database connection string with credentials should be detected."""
    f = tmp_path / "test.py"
    f.write_text('url = "postgresql://user:secretpass@db.example.com:5432/mydb"')
    findings = scan_file(f)
    assert any(r.rule_id == "SEC030" and r.severity == "HIGH" for r in findings)


def test_hardcoded_password_detection(tmp_path):
    """Hardcoded password should be detected."""
    f = tmp_path / "test.py"
    f.write_text('password = "mysecret123"')
    findings = scan_file(f)
    assert any(r.rule_id == "SEC022" for r in findings)


def test_clean_file_no_findings(tmp_path):
    """A file without secrets should produce no findings."""
    f = tmp_path / "test.py"
    f.write_text('def hello():\n    return "hello world"')
    findings = scan_file(f)
    assert len(findings) == 0


def test_scan_directory(tmp_path):
    """scan_directory should find secrets across files."""
    (tmp_path / "a.py").write_text('key = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"')
    (tmp_path / "b.py").write_text('aws = "AKIAIOSFODNN7EXAMPLE"')

    findings = scan_directory(tmp_path)
    rule_ids = {f.rule_id for f in findings}
    assert "SEC004" in rule_ids
    assert "SEC002" in rule_ids


def test_scan_directory_excludes_node_modules(tmp_path):
    """scan_directory should skip node_modules."""
    (tmp_path / "good.py").write_text('key = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"')
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "bad.js").write_text('key = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"')

    findings = scan_directory(tmp_path)
    assert all("node_modules" not in f.file for f in findings)


def test_redaction(tmp_path):
    """Findings should not contain the full secret value in redacted or match."""
    f = tmp_path / "test.py"
    secret = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"
    f.write_text(f'token = "{secret}"')
    findings = scan_file(f)
    sec004 = [finding for finding in findings if finding.rule_id == "SEC004"]
    assert sec004
    for finding in sec004:
        assert secret not in finding.redacted
        assert secret not in finding.match
        assert secret not in repr(finding)
        assert "***" in finding.redacted
        assert "***" in finding.match


def test_env_file_detection(tmp_path):
    """.env-style files should be scanned."""
    env_file = tmp_path / ".env"
    env_file.write_text("API_KEY=" + "sk-ant-" + "x" * 48)

    findings = scan_directory(tmp_path)
    assert len(findings) > 0


def test_scan_directory_skips_symlinks_and_junctions(tmp_path):
    """scan_directory must not follow file symlinks or Windows directory junctions outside root."""
    import os
    import subprocess
    import sys

    outside = tmp_path / "outside"
    outside.mkdir()
    outside_secret = outside / "leaked.py"
    outside_secret.write_text('key = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"')

    scan_root = tmp_path / "scan_root"
    scan_root.mkdir()
    (scan_root / "clean.py").write_text("x = 1\n")

    # Symlink file pointing outside scan_root (skip cleanly if unprivileged Windows refuses symlinks)
    sym_file = scan_root / "sym_leaked.py"
    try:
        os.symlink(outside_secret, sym_file)
    except OSError:
        pass

    # Windows NTFS directory junction pointing outside scan_root
    if sys.platform == "win32":
        junc_dir = scan_root / "junc_outside"
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junc_dir), str(outside)],
            check=True,
            capture_output=True,
        )

    findings = scan_directory(scan_root)
    assert findings == [], f"Expected no findings from outside-root links/junctions, got: {findings}"
