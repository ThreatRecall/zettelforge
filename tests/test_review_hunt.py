"""Exercise the published hunt example offline, including its MCP process boundary."""

# ruff: noqa: S101
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from examples import review_hunt as demo

HUNT = """---
hunt_id: H-0042
output_type: negative_finding
completed_date: 2025-06-22
techniques: [T1059, T1195.002]
---
## LEARN
Review the exercise.
## OBSERVE
Inspect the training notes.
## CHECK
No findings.
## KEEP
Retain the scope.
"""
RULE = """title: Synthetic file event
id: 929a690e-bef0-4204-a928-ef5e620d6fcb
date: 2026-04-01
status: experimental
tags: [attack.t1195.002]
logsource:
    category: file_event
    product: windows
detection:
    selection:
        TargetFilename: example.txt
    condition: selection
"""


def test_review_over_real_stdio_with_synthetic_inputs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fixtures = {"hunt": HUNT.encode(), "rule": RULE.encode()}
    for name, data in fixtures.items():
        monkeypatch.setattr(demo, name.upper(), (name, hashlib.sha256(data).hexdigest()))

    def local_file(url: str, timeout: int) -> io.BytesIO:
        assert timeout > 0
        return io.BytesIO(fixtures[url.removeprefix("https://raw.githubusercontent.com/")])

    monkeypatch.setattr(demo, "urlopen", local_file)
    # Child processes must keep their startup logs in the disposable root.
    unusable_home = tmp_path / "no-home"
    unusable_home.write_text("Not a directory", encoding="utf-8")
    monkeypatch.setenv("HOME", str(unusable_home))
    monkeypatch.setenv("USERPROFILE", str(unusable_home))
    monkeypatch.setenv("AMEM_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_MCP_DECISION_ROOT", str(tmp_path))
    monkeypatch.setenv("ZETTELFORGE_MCP_DECISION_SOURCE_IDS", "[]")
    demo.main()
    assert not (tmp_path / "logs").exists()
    output = capsys.readouterr().out
    assert "H-0042 ended 2025-06-22" in output
    assert "Both sources allowed: T1195.002 and attack.t1195.002" in output
    assert "ATHF only: null" in output
    assert demo.RATIONALE in output
    assert list(tmp_path.iterdir()) == [unusable_home]
    assert unusable_home.read_text(encoding="utf-8") == "Not a directory"


def test_download_fails_before_decoding_modified_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(demo, "urlopen", lambda url, timeout: io.BytesIO(b"\xff"))
    with pytest.raises(RuntimeError, match="Unexpected bytes"):
        demo.download(*demo.HUNT)


@pytest.mark.parametrize(
    ("hunt", "rule"),
    [
        (HUNT.replace("negative_finding", "positive_finding"), RULE),
        (HUNT.replace("## KEEP", "## REMOVE"), RULE),
        (HUNT, RULE.replace("2026-04-01", "2025-06-22")),
        (HUNT, RULE.replace("attack.t1195.002", "attack.t1195.001")),
    ],
)
def test_mismatched_inputs_stop_before_creating_a_journal(
    tmp_path: Path, hunt: str, rule: str
) -> None:
    with pytest.raises(ValueError):
        demo.record_review(tmp_path, hunt, rule)
    assert not (tmp_path / "decisions.sqlite3").exists()


@pytest.mark.parametrize(
    "error", ["version", "protocol", "id", "extra", "duplicate", "empty", "page"]
)
def test_handshake_fails_before_disclosing_case_id(error: str) -> None:
    hello = {
        "protocolVersion": "unexpected" if error == "protocol" else demo.PROTOCOL,
        "serverInfo": {
            "name": "zettelforge",
            "version": "unexpected" if error == "version" else demo.__version__,
        },
    }
    tools = [{"name": name} for name in sorted(demo.TOOLS)]
    if error == "extra":
        tools.append({"name": "zettelforge_remember"})
    if error == "duplicate":
        tools.append(tools[0])
    if error == "empty":
        tools.clear()
    inventory: dict = {"tools": tools}
    if error == "page":
        inventory["nextCursor"] = "more"
    reader = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 0 if error == "id" else 1, "result": hello})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "result": inventory})
        + "\n"
    )
    writer = io.StringIO()
    with pytest.raises(RuntimeError):
        demo.request_replay(writer, reader)
    sent = writer.getvalue()
    assert "tools/call" not in sent
    assert demo.CASE not in sent
