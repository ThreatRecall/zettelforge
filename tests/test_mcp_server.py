"""Lightweight protocol tests for the MCP server.

These tests cover only the parts of the server that must work without
instantiating a MemoryManager — initialize, tools/list, and the lazy
singleton contract. Tool-call behaviour is exercised through the full
MemoryManager path in the existing integration tests.
"""

from __future__ import annotations

import io
import json
import sys

import pytest


@pytest.fixture
def reset_mcp_singleton():
    """Reset the lazy singleton between tests."""
    import zettelforge.mcp.server as server

    original = server._mm
    server._mm = None
    yield
    server._mm = original


def _exchange(payloads: list[dict]) -> list[dict]:
    """Run run_stdio() with the given messages and return parsed responses."""
    import zettelforge.mcp as pkg

    stdin_data = "".join(json.dumps(p) + "\n" for p in payloads)
    saved_stdin, saved_stdout = sys.stdin, sys.stdout
    try:
        sys.stdin = io.StringIO(stdin_data)
        sys.stdout = io.StringIO()
        pkg.run_stdio()
        raw = sys.stdout.getvalue()
    finally:
        sys.stdin, sys.stdout = saved_stdin, saved_stdout

    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def test_sync_returns_only_valid_results(monkeypatch):
    from types import ModuleType

    import zettelforge.mcp.server as server

    monkeypatch.setattr(server, "get_mm", object)
    monkeypatch.setattr("zettelforge.edition.is_enterprise", lambda: True)
    integration = ModuleType("zettelforge_enterprise.opencti_sync")
    monkeypatch.setitem(sys.modules, integration.__name__, integration)

    def sync(*args, **kwargs):
        raise RuntimeError("private upstream detail")

    integration.sync_opencti = sync
    assert server._dispatch("zettelforge_sync", {}, None) == {"error": "OpenCTI sync failed."}
    integration.sync_opencti = lambda *args, **kwargs: None
    assert "error" in server._dispatch("zettelforge_sync", {}, None)
    integration.sync_opencti = lambda *args, **kwargs: {"count": 4}
    assert server._dispatch("zettelforge_sync", {}, None) == {"count": 4}


def test_import_does_not_instantiate_memory_manager():
    """Importing zettelforge.mcp must not create a MemoryManager."""
    import zettelforge.mcp as pkg
    import zettelforge.mcp.server as server

    # Public API is still accessible.
    assert callable(pkg.run_stdio)
    assert isinstance(pkg.TOOLS, list) and len(pkg.TOOLS) == 7

    # Singleton is lazy — not created yet.
    assert server._mm is None, "MemoryManager should not be instantiated on import"


def test_initialize_returns_server_info(reset_mcp_singleton):
    """The `initialize` handshake must work without touching the backend."""
    import zettelforge.mcp.server as server

    [response] = _exchange([{"jsonrpc": "2.0", "id": 0, "method": "initialize"}])

    assert response["jsonrpc"] == "2.0"
    assert response["id"] == 0
    result = response["result"]
    assert result["protocolVersion"]
    assert result["serverInfo"]["name"] == "zettelforge"
    assert result["serverInfo"]["version"]
    assert "tools" in result["capabilities"]

    # Still lazy.
    assert server._mm is None


def test_tools_list_returns_expected_tools(reset_mcp_singleton):
    """`tools/list` must return exactly the seven MCP tools."""
    import zettelforge.mcp.server as server

    [response] = _exchange([{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}])

    tools = response["result"]["tools"]
    names = {t["name"] for t in tools}
    expected = {
        "zettelforge_remember",
        "zettelforge_recall",
        "zettelforge_synthesize",
        "zettelforge_entity",
        "zettelforge_graph",
        "zettelforge_stats",
        "zettelforge_sync",
    }
    assert names == expected

    # Every tool must have a JSON-Schema-shaped input schema.
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert "properties" in tool["inputSchema"]

    # Still lazy — tools/list must not spin up MemoryManager.
    assert server._mm is None


def test_unknown_method_returns_jsonrpc_error(reset_mcp_singleton):
    [response] = _exchange([{"jsonrpc": "2.0", "id": 9, "method": "does/not/exist"}])

    assert response["id"] == 9
    assert response["error"]["code"] == -32601
    assert "Unknown method" in response["error"]["message"]


def test_notifications_initialized_is_silent(reset_mcp_singleton):
    """Notification messages (no id) must not produce a response."""
    responses = _exchange([{"jsonrpc": "2.0", "method": "notifications/initialized"}])
    assert responses == []


def test_threatrecall_tool_name_is_rewritten(monkeypatch, reset_mcp_singleton):
    """The `threatrecall_*` compat alias is mapped to `zettelforge_*`."""
    import zettelforge.mcp.server as server

    captured: dict = {}

    class _FakeMM:
        def get_stats(self) -> dict:
            captured["called"] = True
            return {"total_notes": 0, "retrievals": 0, "entity_index": {}}

    server._mm = _FakeMM()  # type: ignore[assignment]
    try:
        result = server.handle_tool_call("threatrecall_stats", {})
    finally:
        pass  # fixture resets on teardown

    assert captured.get("called") is True
    assert "version" in result
    assert "total_notes" in result


def test_mcp_recall_defaults_to_exclude_superseded_and_returns_provenance(reset_mcp_singleton):
    """Spec 002 FR-009: zettelforge_recall defaults to exclude_superseded=True with provenance."""
    import zettelforge.mcp.server as server
    from zettelforge.note_schema import Content, Embedding, Links, MemoryNote, Metadata, Semantic

    calls: list[dict] = []

    sample = MemoryNote(
        id="note_active_1",
        created_at="2026-12-01T00:00:00",
        updated_at="2026-12-01T00:00:00",
        content=Content(raw="APT28 targets NATO", source_type="report", source_ref="cert-2026-1"),
        semantic=Semantic(context="APT28 targeting", entities=["apt28"]),
        embedding=Embedding(vector=[0.1] * 4, dimensions=4),
        links=Links(superseded_by=None),
        metadata=Metadata(tier="A", tlp="AMBER", memory_tier="hot", salience_score=0.88),
    )

    class _FakeMM:
        def recall(
            self,
            query: str,
            domain: str | None = None,
            k: int = 10,
            exclude_superseded: bool = True,
        ) -> list[MemoryNote]:
            calls.append(
                {
                    "query": query,
                    "domain": domain,
                    "k": k,
                    "exclude_superseded": exclude_superseded,
                }
            )
            return [sample]

    server._mm = _FakeMM()  # type: ignore[assignment]

    res_default = server.handle_tool_call("zettelforge_recall", {"query": "APT28"})
    assert calls[-1]["exclude_superseded"] is True
    item = res_default["results"][0]
    assert item["source_ref"] == "cert-2026-1"
    assert item["created_at"] == "2026-12-01T00:00:00"
    assert item["tlp"] == "AMBER"
    assert item["memory_tier"] == "hot"
    assert item["salience_score"] == pytest.approx(0.88)
    assert item["superseded_by"] is None

    server.handle_tool_call(
        "zettelforge_recall", {"query": "APT28", "exclude_superseded": False}
    )
    assert calls[-1]["exclude_superseded"] is False


def test_mcp_entity_supports_cti_ioc_types_and_routes_actor_aliases(reset_mcp_singleton):
    """Spec 002 FR-010: zettelforge_entity enum includes CTI/IOC types and uses recall_actor."""
    import zettelforge.mcp.server as server
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic

    entity_tool = next(t for t in server.TOOLS if t["name"] == "zettelforge_entity")
    enum_types = set(entity_tool["inputSchema"]["properties"]["type"]["enum"])
    for expected in (
        "actor",
        "intrusion_set",
        "cve",
        "attack_pattern",
        "sigma_rule",
        "ipv4",
        "domain",
        "url",
        "sha256",
        "organization",
    ):
        assert expected in enum_types

    routed: list[tuple[str, str]] = []
    sample = MemoryNote(
        id="note_ent_1",
        created_at="2026-12-01T00:00:00",
        updated_at="2026-12-01T00:00:00",
        content=Content(raw="Fancy Bear T1059", source_type="report", source_ref="feed-1"),
        semantic=Semantic(context="ctx"),
        embedding=Embedding(vector=[0.1] * 4, dimensions=4),
        metadata=Metadata(tier="B", tlp="GREEN", memory_tier="warm"),
    )

    class _FakeMM:
        def recall_actor(self, actor_name: str, k: int = 5) -> list[MemoryNote]:
            routed.append(("recall_actor", actor_name))
            return [sample]

        def recall_entity(
            self, entity_type: str, entity_value: str, k: int = 5
        ) -> list[MemoryNote]:
            routed.append(("recall_entity", f"{entity_type}:{entity_value}"))
            return [sample]

    server._mm = _FakeMM()  # type: ignore[assignment]

    actor_res = server.handle_tool_call(
        "zettelforge_entity", {"type": "actor", "value": "Fancy Bear"}
    )
    assert routed[-1] == ("recall_actor", "Fancy Bear")
    assert actor_res["results"][0]["source_ref"] == "feed-1"
    assert actor_res["results"][0]["tlp"] == "GREEN"

    ttp_res = server.handle_tool_call(
        "zettelforge_entity", {"type": "attack_pattern", "value": "T1059"}
    )
    assert routed[-1] == ("recall_entity", "attack_pattern:T1059")
    assert ttp_res["count"] == 1


def test_recall_actor_resolves_alias_and_exclude_superseded_does_not_crowd_out(
    tmp_path, monkeypatch
):
    """End-to-end check on real SQLite MemoryManager for Codex/Devin PR #227 findings."""
    from zettelforge.memory_manager import MemoryManager

    monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
    mm = MemoryManager(
        jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
    )
    try:
        n1, _ = mm.remember("APT28 deployed Zebrocy against European ministries.", domain="cti", sync=True)
        # Alias "Fancy Bear" should resolve to canonical "apt28" and find n1
        hits = mm.recall_actor("Fancy Bear", k=5)
        assert any(n.id == n1.id for n in hits)

        # Supersede n1 with n2, then verify recall(k=1, exclude_superseded=True) returns n2
        n2, _ = mm.remember(
            "APT28 replaced Zebrocy with HeadLace in European ministries.",
            domain="cti",
            sync=True,
        )
        n1.links.superseded_by = n2.id
        mm.store.rewrite_note(n1)

        active = mm.recall("APT28 Zebrocy European ministries", domain="cti", k=1, exclude_superseded=True)
        assert len(active) == 1
        assert active[0].id == n2.id
    finally:
        mm.store.close()


def test_mcp_phase2_max_tlp_and_expanded_ioc_enum(monkeypatch):
    """Spec 002 Phase 2: MCP forwards max_tlp and exposes ipv6/cidr/asn/yara_rule."""
    import zettelforge.mcp.server as server
    from zettelforge.note_schema import Content, MemoryNote, Metadata

    entity_tool = next(t for t in server.TOOLS if t["name"] == "zettelforge_entity")
    enum_vals = set(entity_tool["inputSchema"]["properties"]["type"]["enum"])
    for expected in ("ipv6", "cidr", "asn", "yara_rule"):
        assert expected in enum_vals
    assert "max_tlp" in entity_tool["inputSchema"]["properties"]

    recall_tool = next(t for t in server.TOOLS if t["name"] == "zettelforge_recall")
    assert "max_tlp" in recall_tool["inputSchema"]["properties"]

    synth_tool = next(t for t in server.TOOLS if t["name"] == "zettelforge_synthesize")
    assert "max_tlp" in synth_tool["inputSchema"]["properties"]

    from zettelforge.note_schema import Embedding, Semantic

    calls: list[tuple] = []
    sample = MemoryNote(
        id="n-tlp",
        created_at="2026-12-01T00:00:00",
        updated_at="2026-12-01T00:00:00",
        content=Content(raw="ASN AS13335 sighting", source_type="report", source_ref="asn-feed"),
        semantic=Semantic(context="asn", keywords=[], tags=["cti"], entities=["as13335"]),
        embedding=Embedding(vector=[0.0] * 4, model="test"),
        metadata=Metadata(domain="cti", tlp="TLP:GREEN"),
    )

    class _FakeMM:
        def recall(self, query, **kwargs):
            calls.append(("recall", kwargs))
            return [sample]

        def recall_entity(self, etype, val, **kwargs):
            calls.append(("recall_entity", etype, val, kwargs))
            return [sample]

        def synthesize(self, query, **kwargs):
            calls.append(("synthesize", kwargs))
            return {
                "synthesis": {"answer": "ok"},
                "metadata": {"sources_count": 1, "tlp": "TLP:GREEN"},
            }

    monkeypatch.setattr(server, "get_mm", lambda: _FakeMM())

    server.handle_tool_call("zettelforge_recall", {"query": "AS13335", "max_tlp": "TLP:GREEN"})
    assert calls[-1] == (
        "recall",
        {"domain": None, "k": 10, "exclude_superseded": True, "max_tlp": "TLP:GREEN"},
    )

    server.handle_tool_call(
        "zettelforge_entity", {"type": "asn", "value": "AS13335", "max_tlp": "TLP:GREEN"}
    )
    assert calls[-1] == ("recall_entity", "asn", "AS13335", {"k": 5, "max_tlp": "TLP:GREEN"})

    synth_out = server.handle_tool_call(
        "zettelforge_synthesize", {"query": "AS13335", "max_tlp": "TLP:GREEN"}
    )
    assert calls[-1] == ("synthesize", {"format": "direct_answer", "k": 10, "max_tlp": "TLP:GREEN"})
    assert synth_out["tlp"] == "TLP:GREEN"


@pytest.mark.parametrize(
    ("citations", "status", "unknown"),
    [(["note_real"], "verified", []), (["note_missing"], "invalid", ["note_missing"]), ([], "uncited", [])],
)
def test_mcp_synthesis_evidence(monkeypatch, citations, status, unknown):
    import zettelforge.mcp.server as server

    sources = [{"note_id": "note_real", "source_ref": "meeting-minutes", "tlp": "TLP:GREEN"}]

    class FakeManager:
        def synthesize(self, query, **kwargs):
            return {
                "synthesis": {"answer": "Summary", "sources": citations},
                "metadata": {"tlp": "TLP:GREEN"},
                "sources": sources,
            }

    monkeypatch.setattr(server, "get_mm", FakeManager)
    result = server.handle_tool_call("zettelforge_synthesize", {"query": "summary"})
    assert result["sources"] == sources and result["sources_count"] == 1
    assert result["citation_verification"] == {
        "status": status, "unknown_ids": unknown, "cited_ids": citations,
    }


def test_mcp_stdio_marked_round_trip(tmp_path, monkeypatch, reset_mcp_singleton):
    from zettelforge import MemoryManager
    import zettelforge.mcp.server as server

    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")
    from zettelforge.config import get_config

    monkeypatch.setattr(get_config().enrichment, "enabled", False)
    mm = MemoryManager(jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "vectors"))
    monkeypatch.setattr(server, "get_mm", lambda: mm)

    def call(name, **arguments):
        response, = _exchange([{
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "zettelforge_" + name, "arguments": arguments},
        }])
        assert not response["result"].get("isError"), response
        return json.loads(response["result"]["content"][0]["text"])

    try:
        saved = call("remember", content="Blue Heron audit minutes", source="minutes",
                     tlp="TLP:GREEN", evolve=False)
        assert saved["tlp"] == "TLP:GREEN"
        result = call("recall", query="Blue Heron", max_tlp="TLP:GREEN")
        note = result["results"][0]
        assert note["id"] == saved["note_id"]
        assert note["source_ref"] == "minutes" and note["tlp"] == "TLP:GREEN"
        assert call("recall", query="Blue Heron", max_tlp="TLP:CLEAR")["count"] == 0
    finally:
        mm.flush()
        mm.store.close()
