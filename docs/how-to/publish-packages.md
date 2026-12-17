---
title: Publish to PyPI and npm
description: Release ZettelForge from a stable GitHub tag, verify both public packages and recover a partial publication.
diataxis_type: how-to
audience: Maintainers
last_updated: "2026-12-14"
---

# Publish to PyPI and npm

Publishing a stable GitHub release tagged `vX.Y.Z` starts both package
workflows. A tag push alone, a draft or a prerelease does not publish
the packages. Run the commands below from the ZettelForge checkout.

## Check credentials before release

- **PyPI** uses [trusted publishing](https://docs.pypi.org/trusted-publishers/)
  with GitHub OIDC. Keep the publisher bound to `ThreatRecall/zettelforge`
  and `publish.yml`.
- **npm** uses the repository Actions secret `NPM_ACCESS_TOKEN`. The
  workflow supplies it to npm as `NODE_AUTH_TOKEN`. It ignores the former
  `NPM_TOKEN` secret. Use a granular token with write access limited to
  `zettelforge` and permission to publish unattended. Set a reminder to
  rotate it before expiration. Replace it in GitHub's Actions secrets,
  verify access and revoke the old token. Keep credentials out of chat,
  source files, command arguments and logs.

After rotation, check an existing release without uploading anything.
The npm workflow's manual `publish` input defaults to `false`.

```bash
gh workflow run publish-npm.yml --ref master -f tag=v2.13.1 -f publish=false
```

Review the [npm workflow run](https://github.com/ThreatRecall/zettelforge/actions/workflows/publish-npm.yml).
Only a real publication exercises the final registry write.

## Publish and verify

1. Match the version in `pyproject.toml`, `src/zettelforge/__init__.py`,
   `packages/npm/package.json` and all version fields in `server.json`.
   Update the changelog, installation examples and `extra.version` in
   `mkdocs.yml`. Merge the changes into `master` after CI passes.
2. Tag the tested commit and publish the corresponding stable
   [GitHub release](https://github.com/ThreatRecall/zettelforge/releases).
3. Check the [PyPI run](https://github.com/ThreatRecall/zettelforge/actions/workflows/publish.yml)
   and the [npm run](https://github.com/ThreatRecall/zettelforge/actions/workflows/publish-npm.yml).
   The launcher asks `uvx` for the exact Python version, so npm waits for
   the matching wheel and source distribution on PyPI. The npm upload
   requests provenance. The workflow then checks the public npm archive.
4. Allow several minutes for registry caches to refresh. Confirm the
   version on [PyPI](https://pypi.org/project/zettelforge/#files) and
   [npm](https://www.npmjs.com/package/zettelforge). In a fresh environment,
   substitute the released version below and [verify MCP discovery](set-up-mcp-server.md#2-verify-discovery).

```bash
python -m pip install zettelforge==2.13.1
npm view zettelforge@2.13.1 version dist.integrity --registry=https://registry.npmjs.org/
npx --yes zettelforge@2.13.1
```

## Check the MCP Registry entry

The manifest advertises the npm launcher for ordinary tools. The default
PyPI command starts the demo CLI. Python users can select the
[MCP executable explicitly](set-up-mcp-server.md#1-choose-a-launcher).
Keep the existing `io.github.rolandpg/zettelforge` identity unless a
namespace migration has been arranged.

After both packages are available, verify that the npm launcher initializes
with the release version and lists exactly the seven ordinary tools. Use the
[official publisher](https://modelcontextprotocol.io/registry/quickstart)
from the checkout with an account authorized for that namespace.

```bash
mcp-publisher validate server.json
mcp-publisher login github
mcp-publisher publish --skip-existing server.json
```

Check the [live entry](https://registry.modelcontextprotocol.io/v0.1/servers?search=zettelforge)
for the expected version, canonical repository, package, and stdio transport.
Test the generated client command on a clean host. A package release by
itself does not update the MCP Registry.

## Recover a partial release

Check both registries first. A timeout can follow a successful upload.
If npm reports a staged version, check **Staged Packages** on npmjs.com
and review the pending archive before approving it with two-factor
authentication. Do not resubmit a staged or published version.

After fixing the cause, start a fresh dispatch from `master` so it uses
the current workflow. Re-running an old job uses its original revision.
Replace `vX.Y.Z` with the existing release tag. Run only the command
for the missing package.

**If either PyPI file is missing**, restore the Python package first.
Manual recovery skips an already uploaded distribution and verifies
that both the wheel and source archive are public. Automatic releases
still fail on a duplicate upload.

```bash
gh workflow run publish.yml --ref master -f tag=vX.Y.Z
```

**If npm is missing**, verify the Actions secret's name, package scope
and expiry, then explicitly enable the upload.

```bash
gh workflow run publish-npm.yml --ref master -f tag=vX.Y.Z -f publish=true
```

If the npm version already exists, the workflow verifies it without
replacing it. A content mismatch needs investigation and a new version
for any corrected files.
