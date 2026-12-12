"""Spec 007. Verify both discovery and enforcement on the JSON-RPC boundary."""

# ruff: noqa: S101

import io
import json
import os
import sqlite3
import sys
from datetime import UTC, datetime, timedelta, timezone

import pytest

from tests.test_decision_history import READER, TEXT, Clock, fact, ids, reconcile, verdict
from zettelforge import DecisionMemory
from zettelforge.mcp import server
from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
from zettelforge.sqlite_backend import SQLiteBackend

ENV = "ZETTELFORGE_MCP_DECISION_"
TOOL = "zettelforge_decision_"
START = datetime.now(UTC) - timedelta(hours=6)
AT = START + timedelta(hours=1)
LATER = AT + timedelta(hours=1)
CASE = {"case_id": "case"}
NODE = {"subject_type": "team", "subject": "A"}
POLICY = {"policy_revision": "policy-9"}


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for key in list(os.environ):
        if key.startswith(ENV):
            monkeypatch.delenv(key)
    monkeypatch.setattr(server, "get_mm", lambda: pytest.fail("Ordinary manager was opened"))


def _configure(root, monkeypatch):
    monkeypatch.setenv(ENV + "ROOT", str(root))
    monkeypatch.setenv(ENV + "TENANT_ID", "north")
    monkeypatch.setenv(ENV + "DOMAIN", "ops")
    monkeypatch.setenv(ENV + "MAX_TLP", "AMBER")


@pytest.fixture
def journal(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    clock = Clock(START)
    db = DecisionMemory(tmp_path, tenant_id="north", clock=clock)
    reconcile(db, START)
    db.record_fact(fact(valid_from=START, valid_until=None), source_text=TEXT)
    clock.now = AT
    db.record_decision(verdict(decided_at=AT))
    clock.now = LATER
    return db


def _exchange(*calls):
    requests = [{"method": "tools/list"}] + [
        {"method": "tools/call", "params": {"name": name, "arguments": args}}
        for name, args in calls
    ]
    data = "".join(
        json.dumps({"jsonrpc": "2.0", "id": i, **entry}) + "\n" for i, entry in enumerate(requests)
    )
    with pytest.MonkeyPatch.context() as patch:
        out = io.StringIO()
        patch.setattr(sys, "stdin", io.StringIO(data))
        patch.setattr(sys, "stdout", out)
        server.run_stdio()
    replies = [json.loads(line)["result"] for line in out.getvalue().splitlines()]
    assert len(replies) == len(requests)
    items = []
    for response in replies[1:]:
        item = json.loads(response["content"][0]["text"])
        assert response.get("isError", False) is ("error" in item)
        items.append(item)
    return replies[0]["tools"], items


def _read(operation, **kwargs):
    return _exchange((TOOL + operation, kwargs))[1][0]


def test_default_and_decision_profiles_are_mutually_exclusive(tmp_path, monkeypatch):
    tools, [denied] = _exchange((TOOL + "replay", CASE))
    assert tools == server.TOOLS and len(tools) == 7
    assert denied == {"error": "Tool unavailable."}
    _configure(tmp_path, monkeypatch)
    DecisionMemory(tmp_path, tenant_id="north")
    tools, errors = _exchange(
        *((tool["name"], {}) for tool in server.TOOLS),
        ("threatrecall_recall", {}),
        ("threatrecall_decision_replay", CASE),
        (TOOL + "record_fact", {}),
        (TOOL + "record_decision", {}),
        (TOOL + "reconcile", {}),
    )
    assert {t["name"] for t in tools} == {
        TOOL + key for key in ("replay", "history", "traverse", "precedents")
    }
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
    assert all(t["inputSchema"]["additionalProperties"] is False for t in tools)
    assert all(item == denied for item in errors)
    assert server.handle_tool_call("zettelforge_remember", {"content": "ignored"}) == denied


def test_incomplete_setup_never_creates_a_store_or_falls_back(tmp_path, monkeypatch):
    root = tmp_path / "missing"
    monkeypatch.setenv(ENV + "ROOT", str(root))
    assert _exchange()[0] == []
    _configure(root, monkeypatch)
    assert _exchange()[0] == []
    assert not root.exists()
    root.mkdir()
    assert _exchange()[0] == []
    assert not list(root.iterdir())
    path = root / "decisions.sqlite3"
    path.touch(mode=0o600)
    assert _exchange()[0] == []
    assert path.read_bytes() == b""


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("TENANT_ID", "south"),
        ("DOMAIN", " "),
        ("MAX_TLP", "unknown"),
        ("ROOT", "."),
        ("SOURCE_IDS", "null"),
        ("SOURCE_IDS", '"report"'),
        ("SOURCE_IDS", "not-json"),
        ("SOURCE_IDS", '[""]'),
        ("SOURCE_IDS", "[123]"),
        ("SOURCE_ID", "report"),
    ],
)
def test_invalid_config_never_exposes_ordinary_tools(journal, monkeypatch, key, value):
    monkeypatch.setenv(ENV + key, value)
    tools, items = _exchange((TOOL + "replay", CASE), ("zettelforge_recall", {}))
    assert tools == []
    assert items == [{"error": "Tool unavailable."}] * 2


def test_replay_history_and_traversal_obey_both_time_axes(journal):
    journal.record_fact(
        fact("f2", prior_revision_id="f1", valid_from=START, valid_until=AT),
        source_text=TEXT,
    )
    journal.record_decision(
        verdict(revision_id="d2", prior_revision_id="d1", decided_at=LATER, reversed=True)
    )
    when = AT.astimezone(timezone(timedelta(hours=5, minutes=30))).isoformat()
    after = LATER.isoformat().replace("+00:00", "Z")
    original = _read("replay", **CASE, known_at=when)["replay"]
    assert original == journal.replay("case", READER, known_at=AT)
    assert ids(original["current_evidence"]) == ["f1"]
    corrected = _read("replay", **CASE, known_at=after, valid_at=when)["replay"]
    assert corrected == journal.replay("case", READER, valid_at=AT, known_at=LATER)
    assert corrected["decision"]["revision_id"] == "d1"
    assert corrected["current_evidence"] == []
    assert corrected["evidence"][0]["quote"] == "Résumé"
    assert "corrected" in corrected["reasons"]
    assert ids(_read("traverse", **NODE, known_at=when)["edges"]) == ["f1"]
    assert not _read("traverse", **NODE, known_at=after, valid_at=when)["edges"]
    assert ids(_read("history", **CASE, known_at=when)["history"]) == ["d1"]
    latest = _read("history", **CASE, limit=1)
    assert latest["truncated"] and ids(latest["history"]) == ["d2"]
    assert not _read("precedents", **POLICY)["precedents"]


def test_truncation_is_applied_to_authorized_results(journal):
    journal.record_fact(
        fact("extra", fact_id="extra", valid_from=START, valid_until=None),
        source_text=TEXT,
    )
    journal.record_decision(verdict(revision_id="second", case_id="case-2", decided_at=LATER))
    journal.record_fact(
        fact("hidden", fact_id="hidden", valid_from=START, valid_until=None, tlp="RED"),
        source_text=TEXT,
    )
    edges = _read("traverse", **NODE, limit=2)
    assert not edges["truncated"] and ids(edges["edges"]) == ["extra", "f1"]
    assert _read("traverse", **NODE, limit=1)["truncated"]
    cases = _read("precedents", **POLICY, limit=1)
    assert cases["truncated"] and cases["precedents"][0]["decision"]["case_id"] == "case-2"
    assert not _read("precedents", **POLICY, limit=2)["truncated"]


def test_scope_filters_and_live_revocation_are_applied_to_older_cutoffs(journal, monkeypatch):
    calls = (
        (TOOL + "replay", {**CASE, "known_at": AT.isoformat()}),
        (TOOL + "history", CASE),
        (TOOL + "traverse", NODE),
        (TOOL + "precedents", POLICY),
    )
    hidden = [
        {"replay": None},
        {"history": [], "truncated": False},
        {"edges": [], "truncated": False},
        {"precedents": [], "truncated": False},
    ]
    assert _read("replay", case_id="absent") == hidden[0]
    for key, value in (
        ("SOURCE_IDS", "[]"),
        ("SOURCE_IDS", '["other"]'),
        ("MAX_TLP", "CLEAR"),
        ("DOMAIN", "different"),
    ):
        with monkeypatch.context() as patch:
            patch.setenv(ENV + key, value)
            assert _exchange(*calls)[1] == hidden
    monkeypatch.setenv(ENV + "SOURCE_IDS", '["report"]')
    assert _exchange(*calls)[1][0]["replay"]["decision"]["case_id"] == "case"
    reconcile(journal, LATER, blocked=True)
    assert _exchange(*calls)[1] == hidden


def test_no_client_override_or_implicit_argument_coercion(journal):
    bad = [
        ("replay", {}),
        ("replay", None),
        ("replay", {**CASE, "known_at": None}),
        ("replay", {"case_id": " case "}),
        ("replay", {"case_id": "c" * 257}),
        ("history", {**CASE, "valid_at": AT.isoformat()}),
        ("precedents", {**POLICY, "known_at": AT.isoformat()}),
        ("traverse", {**NODE, "max_depth": 6}),
        ("traverse", {**NODE, "max_depth": True}),
        ("traverse", {**NODE, "subject": "a" * 2049}),
    ]
    bad += [("history", {**CASE, "limit": value}) for value in (False, 1.0, -1, "5", 51, None)]
    bad += [
        ("replay", {**CASE, key: "sensitive"})
        for key in (
            "domain",
            "max_tlp",
            "source_ids",
            "tenant_id",
            "root",
            "path",
            "scope",
            "clock",
        )
    ]
    bad += [
        ("replay", {**CASE, "valid_at": value})
        for value in (
            "2026-01-01",
            "2026-01-01T00:00:00",
            "2026-01-01T00:00:00+00:62",
            "2026-01-01T00:00:00.1234567Z",
            "2026-02-30T00:00:00Z",
            "0001-01-01T00:00:00+05:00",
            "9999-12-31T23:59:59-05:00",
            42,
        )
    ]
    _, outputs = _exchange(*((TOOL + name, args) for name, args in bad))
    assert outputs == [{"error": "Invalid decision tool arguments."}] * len(bad)


def test_journal_restrictions_are_enforced_in_sqlite_and_at_the_api(journal, tmp_path):
    db = DecisionMemory(tmp_path, tenant_id="north", read_only=True)
    assert db.replay("case", READER)["decision"]["case_id"] == "case"
    with pytest.raises(PermissionError):
        reconcile(db, LATER)
    with pytest.raises(PermissionError):
        db.record_fact(fact(), source_text=TEXT)
    with pytest.raises(PermissionError):
        db.record_decision(verdict())
    with db._journal.transaction() as tx, pytest.raises(sqlite3.OperationalError, match="readonly"):
        tx.db.execute("CREATE TABLE unexpected (id INTEGER)")
    for limit in (False, 0, 101, 1.0):
        with pytest.raises(ValueError):
            db.history("case", READER, limit=limit)
        with pytest.raises(ValueError):
            db.traverse(READER, **NODE, limit=limit)


def test_linked_note_restrictions_checked_on_each_read(monkeypatch, tmp_path):
    _configure(tmp_path, monkeypatch)
    store = SQLiteBackend(data_dir=tmp_path)
    store.initialize()
    try:
        note = MemoryNote(
            id="report",
            created_at=START.isoformat(),
            updated_at=START.isoformat(),
            content=Content(raw=TEXT, source_type="observation", source_ref="memo"),
            semantic=Semantic(context=""),
            embedding=Embedding(),
            metadata=Metadata(domain="ops", tlp="TLP:GREEN"),
        )
        store.write_note(note)
        db = DecisionMemory(
            tmp_path, tenant_id="north", clock=Clock(AT), note_lookup=store.get_note_by_id
        )
        db.record_note_fact(fact(valid_from=START, valid_until=None))
        db.record_decision(verdict(decided_at=AT))
        profile = server.decision_profile()
        assert profile.call(TOOL + "replay", CASE)["replay"]["evidence"][0]["quote"] == "Résumé"
        note.metadata.tlp = "TLP:RED"
        store.rewrite_note(note)
        old = {**CASE, "known_at": AT.isoformat()}
        assert profile.call(TOOL + "replay", old) == {"replay": None}
    finally:
        store.close()

    notes = tmp_path / "zettelforge.db"
    notes.rename(tmp_path / "unavailable.db")
    assert profile.call(TOOL + "replay", old) == {"replay": None}
    assert not notes.exists()
    notes.write_bytes(b"corrupt")
    assert profile.call(TOOL + "replay", old) == {"replay": None}


@pytest.mark.skipif(os.name != "posix", reason="Requires local POSIX symlinks and mode bits")
def test_symlinked_journal_or_root_cannot_redirect_a_profile(tmp_path, monkeypatch):
    root = tmp_path / "real"
    DecisionMemory(root, tenant_id="north")
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    _configure(alias, monkeypatch)
    assert _exchange()[0] == []
    _configure(tmp_path, monkeypatch)
    (tmp_path / "decisions.sqlite3").symlink_to(root / "decisions.sqlite3")
    assert _exchange()[0] == []
    _configure(root, monkeypatch)
    profile = server.decision_profile()
    assert len(profile.tools) == 4
    (root / "decisions.sqlite3").chmod(0o644)
    assert "error" in profile.call(TOOL + "replay", CASE)


def test_oversized_replay_and_internal_errors_fail_without_echo(journal, monkeypatch):
    quote = "😀" * 16384
    journal.record_fact(
        fact(
            "large",
            fact_id="large",
            valid_from=START,
            valid_until=None,
            quote_start=0,
            quote_end=len(quote),
        ),
        source_text=quote,
    )
    journal.record_decision(
        verdict(case_id="large", revision_id="big", decided_at=LATER, evidence=("large",))
    )
    assert _read("replay", case_id="large") == {
        "error": "Decision result exceeds the response limit."
    }

    def unavailable(*args, **kwargs):
        raise RuntimeError("sensitive traceback")

    monkeypatch.setattr(DecisionMemory, "replay", unavailable)
    assert _read("replay", **CASE) == {"error": "Decision store unavailable."}
