# ZettelForge case review for Hermes

Run `/zfreview case-42` in a private classic Hermes CLI session. The command
compares the evidence revisions pinned to the latest reviewed decision with
the revisions that still apply at its decision time, using today's knowledge.
The human reviewer decides whether to act.

## Try a synthetic case

Use Hermes Agent 1.0.6 and a separate, trusted Python 3.11+ environment for
ZettelForge. From the ZettelForge checkout, run the local tests first.

```sh
uv run --no-project --with zettelforge==2.13.1 python -B -m unittest -v integrations.hermes.test_review
hermes plugins validate integrations/hermes --install-deps
```

The tests use temporary synthetic records, compare the journal bytes before
and after replay, and check denial after access changes. Installing the packages
can require internet access.

1. In the reader environment, install `python -m pip install zettelforge==2.13.1`.
   Follow steps 1 through 3 of [Replay an analyst decision](https://docs.threatrecall.ai/how-to/replay-a-decision/).
   Keep that Python session open. Run `import sys` then `print(sys.executable, folder.name)`
   to obtain the interpreter and journal paths.
2. Copy this plugin directory into a fresh, private Hermes profile as
   `plugins/zettelforge-review/`. The folder must contain `plugin.yaml`
   and `__init__.py` directly. Review the code before enabling it.
3. Merge the following settings into that profile's `config.yaml`.
   Replace both paths with your absolute local paths. On Windows, use
   single-quoted YAML strings for paths containing backslashes.

```yaml
plugins:
  entries:
    zettelforge-review:
      settings:
        python: '/opt/zf-reader/bin/python'
        root: '/srv/zf-training'
        tenant_id: example-team
        domain: ops
        max_tlp: GREEN
        source_ids: ['policy']
```

4. In that profile run `hermes plugins enable zettelforge-review`, restart
   the classic CLI, then enter `/zfreview case-42`. Expect `fact-1` under
   `pinned`, an empty `applicable_at_decision`, and `corrected` in `reasons`.
   A routine expiry after the verdict may also set `needs_review` while
   preserving the evidence that applied at the decision time.
5. Set `source_ids: []` and restart. The same command should return
   `No case is available in this review scope.` Missing and denied cases
   share that response. Close the reader and clean up the synthetic journal
   with `folder.cleanup()` in the original Python session.

Case IDs start with an ASCII letter or digit and contain up to 256 letters,
digits, dots, underscores, colons or hyphens. All six settings are required.
Use a dedicated profile and local OS account per approved scope. A user who
can edit the profile, replace its interpreter, or read the journal files
directly can bypass plugin controls.

## Data flow and limits

- This plugin registers one user-invoked slash command. It exposes no
  model tools, background hooks, search, session imports or case actions.
  The handler rejects gateway, TUI and Desktop calls.
- Each request launches the configured interpreter directly with
  `-IB -m zettelforge.mcp`. It verifies version 2.13.1 and the exact
  [four decision tools](https://docs.threatrecall.ai/how-to/review-decisions-over-mcp/)
  before sending an ID. The child has a 60-second timeout. A version change
  requires a compatibility check and plugin update.
- The reader opens the existing local journal and, for managed note evidence,
  its sibling `zettelforge.db` read-only. ZettelForge opens startup logs in
  a private temporary directory which the plugin removes on normal exit.
  The plugin stores no secrets and makes no network, model or telemetry calls.
- The local reader processes the full replay. The command displays the
  disposition, revision IDs, review flag and reasons. It omits quotations
  and rationales. Treat the output as untrusted case data. Restrict access
  to the terminal, Hermes history, logs, other plugins and model providers
  according to your data handling policy.
