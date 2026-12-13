# ruff: noqa: S101
"""Offline regression tests for the registry checks used on GitHub runners."""

import base64
import hashlib
import io
import json
import tarfile
from pathlib import Path
from urllib.error import HTTPError

import pytest

from scripts import check_release as release

ROOT = Path(__file__).resolve().parents[1]


def test_tag_must_match_every_package_version():
    version = json.loads((ROOT / "packages/npm/package.json").read_bytes())["version"]
    assert release.check_identity(ROOT, f"v{version}") == version
    for tag in ("packages-v1.0.0", "v2.3.4-alpha", "v01.2.3", "v0.0.0", "master"):
        with pytest.raises(ValueError):
            release.check_identity(ROOT, tag)


def test_wait_for_both_non_yanked_python_distributions(monkeypatch):
    receipt = {"info": {"name": "zettelforge", "version": "1.2.3"}, "urls": []}
    monkeypatch.setattr(release, "fetch", lambda url: json.dumps(receipt).encode())
    receipt["urls"].append({"packagetype": "sdist", "yanked": False})
    assert not release.pypi_ready("1.2.3")
    receipt["urls"].append({"packagetype": "bdist_wheel", "yanked": True})
    assert not release.pypi_ready("1.2.3")
    receipt["urls"][1]["yanked"] = False
    assert release.pypi_ready("1.2.3")


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
def test_only_not_found_means_npm_version_missing(monkeypatch, status):
    def unavailable(*args, **kwargs):
        raise HTTPError(release.NPM, status, "unavailable", None, None)

    monkeypatch.setattr(release, "urlopen", unavailable)
    if status == 404:
        assert release.npm_metadata("1.2.3") is None
    else:
        with pytest.raises(HTTPError):
            release.npm_metadata("1.2.3")


def test_delayed_receipts_and_timeout(monkeypatch):
    monkeypatch.setattr(release.time, "sleep", lambda seconds: None)
    states = iter([False, True])
    release.wait_for("propagation", lambda: next(states))
    with pytest.raises(TimeoutError):
        release.wait_for("staged version", lambda: False, timeout=0)


def test_verify_public_archive_against_registry_and_tag(monkeypatch, tmp_path):
    data = io.BytesIO()
    folder = tmp_path / "packages/npm"
    (folder / "bin").mkdir(parents=True)
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for file in release.LAUNCHER:
            (folder / file).write_bytes(b"fixture")
            tar.add(folder / file, arcname="package/" + file)
    version = "1.2.3"
    url = f"{release.NPM}/-/zettelforge-{version}.tgz"
    digest = base64.b64encode(hashlib.sha512(data.getvalue()).digest()).decode()
    dist = {"tarball": url, "integrity": "sha512-" + digest}
    monkeypatch.setattr(release, "npm_metadata", lambda v: {"dist": dist})
    monkeypatch.setattr(release, "fetch", lambda u: None)
    assert not release.npm_ready(version, tmp_path)
    monkeypatch.setattr(release, "fetch", lambda u: data.getvalue())
    assert release.npm_ready(version, tmp_path)
    (folder / "bin/cli.mjs").write_bytes(b"different")
    with pytest.raises(ValueError, match="payload"):
        release.npm_ready(version, tmp_path)
    dist["integrity"] = "sha512-wrong"
    with pytest.raises(ValueError, match="SHA-512"):
        release.npm_ready(version, tmp_path)
    dist["tarball"] = "https://example.invalid/archive"
    with pytest.raises(ValueError, match="tarball URL"):
        release.npm_ready(version, tmp_path)
