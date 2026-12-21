"""Cross-check a published OSS wheel and sdist without installing or unpacking them."""

import argparse
import hashlib
import http.client
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

REPO = "hummbl-io/oss"
WORKFLOW = f"{REPO}/.github/workflows/publish-pypi.yml"
MAX_FILE = 64 * 1024 * 1024


def download(host, path, limit):
    """Use a fixed TLS origin, reject redirects and bound the response size."""
    conn = http.client.HTTPSConnection(host, timeout=30)
    try:
        conn.request("GET", path, headers={"User-Agent": "hummbl-oss-release-check"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"{host} returned HTTP {response.status}")
        data = response.read(limit + 1)
        if not data or len(data) > limit:
            raise ValueError(f"Empty or oversized response from {host}")
        return data
    finally:
        conn.close()


def github(endpoint):
    command = ["gh", "api", "--hostname", "github.com", f"repos/{REPO}/{endpoint}"]
    return json.loads(subprocess.check_output(command, timeout=60))


def release_files(package, version, tag, release, metadata):
    if release["tag_name"] != tag or release["draft"] is not False or release["prerelease"] is not False:
        raise ValueError("Expected a published stable GitHub release for the requested tag")
    info = metadata["info"]
    if info["name"] != package or info["version"] != version:
        raise ValueError("PyPI identity differs from the requested package or version")

    files = metadata["urls"]
    digests = distribution_digests(package, version, files, release["assets"])
    for item in files:
        check_pypi_digest(item, digests)
    return files


def distribution_digests(package, version, files, release_assets):
    stem = f"{package.replace('-', '_')}-{version}"
    expected = sorted([f"{stem}-py3-none-any.whl", f"{stem}.tar.gz"])
    assets = [a for a in release_assets if a["name"].endswith((".whl", ".tar.gz"))]
    if sorted(f["filename"] for f in files) != expected or sorted(a["name"] for a in assets) != expected:
        raise ValueError("Expected exactly one universal wheel and one source archive on both services")
    return {a["name"]: a["digest"] for a in assets if a["state"] == "uploaded"}


def check_pypi_digest(item, digests):
    name = item["filename"]
    digest = item["digests"]["sha256"]
    if item["yanked"] is not False:
        raise ValueError(f"PyPI file is yanked: {name}")
    if not re.fullmatch("[0-9a-f]{64}", digest) or digests.get(name) != f"sha256:{digest}":
        raise ValueError(f"Missing or inconsistent SHA-256 metadata for {name}")


def verify_file(item, directory, ref, commit):
    name = item["filename"]
    origin = "https://files.pythonhosted.org"
    pattern = (
        re.escape(origin) + r"(/packages/[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]+/" + re.escape(name) + ")"
    )
    match = re.fullmatch(pattern, item["url"])
    if not match:
        raise ValueError(f"Unexpected PyPI file URL for {name}")
    data = download("files.pythonhosted.org", match[1], MAX_FILE)
    digest = hashlib.sha256(data).hexdigest()
    if digest != item["digests"]["sha256"]:
        raise ValueError(f"Downloaded bytes differ from release digest for {name}")
    path = directory / name
    path.write_bytes(data)
    subprocess.run(
        [
            "gh",
            "attestation",
            "verify",
            str(path),
            "--hostname",
            "github.com",
            "--repo",
            REPO,
            "--signer-workflow",
            WORKFLOW,
            "--source-ref",
            ref,
            "--source-digest",
            commit,
            "--format",
            "json",
        ],
        check=True,
        timeout=120,
        stdout=subprocess.DEVNULL,
    )
    return {"filename": name, "sha256": digest, "size": len(data)}


def verify(package, version):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", package):
        raise ValueError("Use a lowercase hyphenated package name")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Use a stable X.Y.Z version")
    tag = f"python/{package}/v{version}"
    ref = f"refs/tags/{tag}"
    release = github("releases/tags/" + quote(tag, safe=""))
    commit = github("commits/" + quote(ref, safe=""))["sha"]
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Invalid tag commit")
    metadata = json.loads(download("pypi.org", f"/pypi/{package}/{version}/json", 2 * 1024 * 1024))
    files = release_files(package, version, tag, release, metadata)
    with tempfile.TemporaryDirectory() as directory:
        checked = [verify_file(item, Path(directory), ref, commit) for item in files]
    return {"repository": REPO, "tag": tag, "commit": commit, "workflow": WORKFLOW, "verified": checked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package")
    parser.add_argument("version")
    args = parser.parse_args()
    try:
        result = verify(args.package, args.version)
    except (
        AttributeError,
        ValueError,
        KeyError,
        TypeError,
        OSError,
        http.client.HTTPException,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Release verification incomplete: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
