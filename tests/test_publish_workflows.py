# ruff: noqa: S101
"""Release wiring shared by the PyPI package and its matching npm launcher."""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def workflow(name):
    # BaseLoader reads scalars as strings, including the GitHub Actions key "on".
    source = (WORKFLOWS / name).read_text(encoding="utf-8")
    return yaml.load(source, Loader=yaml.BaseLoader)  # noqa: S506


@pytest.mark.parametrize("name", ["publish.yml", "publish-npm.yml"])
def test_stable_release_and_manual_tag(name):
    config = workflow(name)
    job = config["jobs"]["publish"]
    assert config["on"]["release"]["types"] == ["published"]
    assert config["on"]["workflow_dispatch"]["inputs"]["tag"]["required"] == "true"
    guard = job["if"]
    assert "github.event_name == 'workflow_dispatch' ||" in guard
    assert (
        "startsWith(github.event.release.tag_name, 'v') && !github.event.release.prerelease"
        in guard
    )
    assert "github.event.release.tag_name || inputs.tag" in job["env"]["TAG"]

    steps = job["steps"]
    checkouts = [s["with"] for s in steps if s.get("uses", "").startswith("actions/checkout@")]
    assert all(c["persist-credentials"] == "false" for c in checkouts)
    (source,) = (c for c in checkouts if c.get("path") == "source")
    assert "github.event_name == 'release' && github.sha" in source["ref"]
    assert "format('refs/tags/{0}', inputs.tag)" in source["ref"]
    assert all("${{" not in s.get("run", "") for s in steps)
    assert any('check_release.py identity "$TAG"' in s.get("run", "") for s in steps)


def test_pypi_publishes_the_tagged_build_through_oidc():
    config = workflow("publish.yml")
    job = config["jobs"]["publish"]
    assert job.get("permissions", config.get("permissions"))["id-token"] == "write"
    (upload,) = (
        s for s in job["steps"] if s.get("uses", "").startswith("pypa/gh-action-pypi-publish@")
    )
    assert "password" not in upload.get("with", {})
    assert upload["with"]["skip-existing"] == "${{ github.event_name == 'workflow_dispatch' }}"
    after = job["steps"][job["steps"].index(upload) + 1 :]
    assert any('check_release.py pypi "$TAG"' in s.get("run", "") for s in after)
    assert any("-m build --outdir dist source" in s.get("run", "") for s in job["steps"])


def test_npm_recovery_is_verify_only_by_default():
    config = workflow("publish-npm.yml")
    publish = config["on"]["workflow_dispatch"]["inputs"]["publish"]
    assert (publish["type"], publish["default"]) == ("boolean", "false")
    steps = config["jobs"]["publish"]["steps"]
    (ready,) = (s for s in steps if "check_release.py ready" in s.get("run", ""))
    (upload,) = (s for s in steps if "npm publish " in s.get("run", ""))
    (verify,) = (s for s in steps if "check_release.py verify" in s.get("run", ""))
    assert steps.index(ready) < steps.index(upload) < steps.index(verify)
    assert f"steps.{ready['id']}.outputs.exists == 'false' &&" in upload["if"]
    assert "(github.event_name == 'release' || inputs.publish)" in upload["if"]
    assert "if" not in verify


def test_npm_token_is_step_scoped_and_required():
    config = workflow("publish-npm.yml")
    steps = config["jobs"]["publish"]["steps"]
    (auth,) = (s for s in steps if "npm whoami" in s.get("run", ""))
    (upload,) = (s for s in steps if "npm publish " in s.get("run", ""))
    expression = "${{ secrets.NPM_ACCESS_TOKEN }}"
    assert str(config).count(expression) == 2
    assert all(s["env"]["NODE_AUTH_TOKEN"] == expression for s in (auth, upload))
    assert steps.index(auth) < steps.index(upload)
    assert '-z "$NODE_AUTH_TOKEN"' in auth["run"] and "exit 1" in auth["run"]
    assert "exit 0" not in auth["run"] and "continue-on-error" not in auth
