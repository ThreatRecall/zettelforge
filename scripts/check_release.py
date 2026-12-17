"""Validate the release tag and both public package receipts without registry credentials."""

import argparse
import ast
import base64
import hashlib
import io
import json
import os
import re
import sys
import tarfile
import time
import tomllib
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

NAME = "zettelforge"
NPM = f"https://registry.npmjs.org/{NAME}"
LAUNCHER = {"package.json", "README.md", "bin/cli.mjs"}


def check_identity(source: Path, tag: str) -> str:
    if not re.fullmatch(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", tag):
        raise ValueError("Expected a stable vX.Y.Z release tag")
    version = tag[1:]
    project = tomllib.loads((source / "pyproject.toml").read_text("utf8"))["project"]
    package = json.loads((source / "packages/npm/package.json").read_bytes())
    server = json.loads((source / "server.json").read_bytes())
    # Read the version without importing the tagged application or installing dependencies.
    tree = ast.parse((source / "src/zettelforge/__init__.py").read_bytes())
    runtime = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets)
    ]
    if project["name"] != NAME or package["name"] != NAME:
        raise ValueError("Unexpected package name")
    if runtime != [version] or any(p["version"] != version for p in (project, package, server)):
        raise ValueError(f"Package or server version differs from {tag}")
    # The package-name Python entry point runs the demo CLI. The npm wrapper
    # selects zettelforge-mcp from the matching PyPI version explicitly.
    launcher = {
        "registryType": "npm",
        "identifier": NAME,
        "version": version,
        "transport": {"type": "stdio"},
    }
    if server["packages"] != [launcher] or package.get("mcpName") != server["name"]:
        raise ValueError(f"MCP package metadata differs from {tag}")
    return version


def fetch(url: str) -> bytes | None:
    # A missing version is distinct from a failed authorization or registry outage.
    request = Request(url, headers={"Cache-Control": "no-cache"})  # noqa: S310 - fixed HTTPS registries
    try:
        with urlopen(request, timeout=15) as response:  # noqa: S310
            return response.read()
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def wait_for(label, check, *, timeout=600):
    deadline = time.monotonic() + timeout
    while True:
        try:
            if check():
                sys.stdout.write(f"Verified {label}\n")
                return
        except HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                raise
            sys.stderr.write(f"Registry returned HTTP {exc.code} for {label}\n")
        except (URLError, TimeoutError) as exc:
            sys.stderr.write(f"Registry unavailable for {label} ({type(exc).__name__})\n")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Timed out waiting for {label}")
        sys.stderr.write(f"Waiting for {label}\n")
        time.sleep(15)


def pypi_ready(version: str) -> bool:
    data = fetch(f"https://pypi.org/pypi/{NAME}/{version}/json")
    if data is None:
        return False
    receipt = json.loads(data)
    if receipt["info"]["name"] != NAME or receipt["info"]["version"] != version:
        raise ValueError("Unexpected PyPI package")
    files = {item["packagetype"] for item in receipt["urls"] if not item["yanked"]}
    return {"bdist_wheel", "sdist"} <= files


def npm_metadata(version: str) -> dict | None:
    data = fetch(f"{NPM}/{version}")
    if data is None:
        return None
    package = json.loads(data)
    if package["name"] != NAME or package["version"] != version:
        raise ValueError("Unexpected npm package")
    return package


def verify_launcher(archive: bytes, source: Path) -> None:
    # Repacking on a different host can change gzip metadata. Compare actual files.
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        files = tar.getmembers()
        if len(files) != len(LAUNCHER) or set(tar.getnames()) != {"package/" + p for p in LAUNCHER}:
            raise ValueError("Unexpected launcher file list")
        for member in files:
            path = member.name.removeprefix("package/")
            if (
                not member.isfile()
                or tar.extractfile(member).read() != (source / "packages/npm" / path).read_bytes()
            ):
                raise ValueError(f"npm payload differs from tagged {path}")


def npm_ready(version: str, source: Path) -> bool:
    package = npm_metadata(version)
    if package is None:
        return False
    url = f"{NPM}/-/{NAME}-{version}.tgz"
    if package["dist"]["tarball"] != url:
        raise ValueError("Unexpected npm tarball URL")
    data = fetch(url)
    if data is None:
        return False
    digest = base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")
    if package["dist"]["integrity"] != f"sha512-{digest}":
        raise ValueError("npm tarball failed SHA-512 verification")
    verify_launcher(data, source)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["identity", "pypi", "ready", "verify"])
    parser.add_argument("tag")
    args = parser.parse_args()
    source = Path("source")
    version = check_identity(source, args.tag)
    if args.step == "ready":
        packed = Path(os.environ["RUNNER_TEMP"]) / f"{NAME}-{version}.tgz"
        verify_launcher(packed.read_bytes(), source)
    if args.step in {"pypi", "ready"}:
        wait_for(f"PyPI wheel and sdist {version}", lambda: pypi_ready(version))
    if args.step == "ready":
        exists = npm_metadata(version) is not None
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf8") as out:
            print(f"exists={str(exists).lower()}", file=out)
    elif args.step == "verify":
        wait_for(f"public npm tarball {version}", lambda: npm_ready(version, source))


if __name__ == "__main__":
    main()
