"""Spec 002 Phase 2 tests: TLP enforcement, bundled CTI aliases, IOC refanging, and temporal edges."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from zettelforge.alias_resolver import AliasResolver
from zettelforge.entity_indexer import EntityExtractor
from zettelforge.governance_validator import (
    TLPEgressViolationError,
    assert_tlp_cloud_egress_allowed,
    max_tlp_marking,
    normalize_tlp,
    tlp_allowed,
    tlp_rank,
)
from zettelforge.graph_retriever import GraphRetriever, StoreGraphSource
from zettelforge.knowledge_graph import KnowledgeGraph, is_edge_temporally_valid
from zettelforge.memory_manager import MemoryManager
from zettelforge.note_schema import Content, MemoryNote, Metadata
from zettelforge.sqlite_backend import SQLiteBackend


class TestTLPHierarchyAndEgress:
    """T201 / T202: TLP hierarchy, read filtering, synthesis HWM, and cloud egress guard."""

    def test_tlp_normalization_and_ordering(self):
        assert tlp_rank("") == 0
        assert tlp_rank("CLEAR") == 0
        assert tlp_rank("TLP:WHITE") == 0
        assert tlp_rank("tlp:green") == 1
        assert tlp_rank("AMBER") == 2
        assert tlp_rank("TLP:AMBER+STRICT") == 3
        assert tlp_rank("amber_strict") == 3
        assert tlp_rank("TLP:RED") == 4
        # Unknown non-empty markings fail closed at RED (4)
        assert tlp_rank("TOP-SECRET-EYES-ONLY") == 4

        assert normalize_tlp("") == ""
        assert normalize_tlp("white") == "TLP:CLEAR"
        assert normalize_tlp("amber+strict") == "TLP:AMBER+STRICT"
        assert normalize_tlp("red") == "TLP:RED"

        assert tlp_allowed("TLP:RED", None) is True
        assert tlp_allowed("TLP:GREEN", "TLP:GREEN") is True
        assert tlp_allowed("TLP:AMBER", "TLP:GREEN") is False
        assert tlp_allowed("TLP:AMBER+STRICT", "TLP:AMBER") is False
        assert tlp_allowed("TLP:CLEAR", "TLP:AMBER") is True

        assert max_tlp_marking(["", "TLP:GREEN", "AMBER"]) == "TLP:AMBER"
        assert max_tlp_marking(["TLP:GREEN", "TLP:AMBER+STRICT"]) == "TLP:AMBER+STRICT"
        assert max_tlp_marking([]) == "TLP:CLEAR"

    def test_cloud_llm_egress_guard(self, monkeypatch):
        from zettelforge.note_schema import Embedding, Semantic

        def _make_note(nid: str, raw: str, tlp: str) -> MemoryNote:
            now = datetime.now(UTC).replace(tzinfo=None).isoformat()
            return MemoryNote(
                id=nid,
                created_at=now,
                updated_at=now,
                content=Content(raw=raw, source_type="report", source_ref=nid),
                semantic=Semantic(context=raw, keywords=[], tags=["cti"], entities=[]),
                embedding=Embedding(vector=[0.0] * 4, model="test"),
                metadata=Metadata(tlp=tlp),
            )

        clear_note = _make_note("n-clear", "public", "TLP:CLEAR")
        amber_note = _make_note("n-amber", "org", "TLP:AMBER")
        strict_note = _make_note("n-strict", "strict", "TLP:AMBER+STRICT")
        red_note = _make_note("n-red", "secret", "TLP:RED")

        # Local / Ollama / Mock providers always permitted
        assert_tlp_cloud_egress_allowed([red_note, strict_note], provider="local")
        assert_tlp_cloud_egress_allowed([red_note, strict_note], provider="ollama")
        assert_tlp_cloud_egress_allowed([red_note, strict_note], provider="mock")

        # Cloud litellm allows CLEAR/AMBER by default, blocks AMBER+STRICT and RED
        monkeypatch.delenv("ZETTELFORGE_CLOUD_MAX_TLP", raising=False)
        assert_tlp_cloud_egress_allowed([clear_note, amber_note], provider="litellm")

        with pytest.raises(TLPEgressViolationError) as exc_strict:
            assert_tlp_cloud_egress_allowed([amber_note, strict_note], provider="litellm")
        assert exc_strict.value.note_ids == ["n-strict"]
        assert exc_strict.value.highest_tlp == "TLP:AMBER+STRICT"

        with pytest.raises(TLPEgressViolationError) as exc_red:
            assert_tlp_cloud_egress_allowed([clear_note, red_note], provider="litellm")
        assert exc_red.value.note_ids == ["n-red"]
        assert exc_red.value.highest_tlp == "TLP:RED"

        # Explicit operator env override can tighten or relax ceiling
        monkeypatch.setenv("ZETTELFORGE_CLOUD_MAX_TLP", "TLP:GREEN")
        with pytest.raises(TLPEgressViolationError):
            assert_tlp_cloud_egress_allowed([amber_note], provider="litellm")

        monkeypatch.setenv("ZETTELFORGE_CLOUD_MAX_TLP", "TLP:RED")
        assert_tlp_cloud_egress_allowed([red_note], provider="litellm")

    def test_memory_manager_and_synthesis_tlp_enforcement(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            n_green, _ = mm.remember(
                "APT28 public phishing advisory referencing CVE-2026-4401 and Cobalt Strike.",
                domain="cti",
                metadata=Metadata(domain="cti", tlp="TLP:GREEN"),
                sync=True,
            )
            n_red, _ = mm.remember(
                "Classified partner telemetry on APT28 eyes-only victim network targeting.",
                domain="cti",
                metadata=Metadata(domain="cti", tlp="TLP:RED"),
                sync=True,
            )

            # Unfiltered recall returns both; max_tlp="TLP:GREEN" excludes TLP:RED
            green_only = mm.recall(
                "APT28 targeting advisory", domain="cti", k=5, max_tlp="TLP:GREEN"
            )
            green_ids = {n.id for n in green_only}
            assert n_green.id in green_ids
            assert n_red.id not in green_ids

            # recall_entity and recall_actor honor max_tlp
            ent_green = mm.recall_entity("cve", "CVE-2026-4401", k=5, max_tlp="GREEN")
            assert {n.id for n in ent_green} == {n_green.id}

            actor_green = mm.recall_actor("Fancy Bear", k=5, max_tlp="TLP:GREEN")
            assert n_green.id in {n.id for n in actor_green}
            assert n_red.id not in {n.id for n in actor_green}

            # get_context honors max_tlp
            ctx = mm.get_context("APT28 targeting advisory", domain="cti", k=5, max_tlp="TLP:GREEN")
            assert n_red.id not in ctx

            # synthesize annotates high-water-mark TLP
            synth_green = mm.synthesize("APT28 targeting advisory", k=5, max_tlp="TLP:GREEN")
            assert synth_green["metadata"]["tlp"] == "TLP:GREEN"
            assert all(s["note_id"] != n_red.id for s in synth_green["sources"])

            # Switching provider to litellm blocks synthesis containing TLP:RED note
            monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "litellm")
            monkeypatch.delenv("ZETTELFORGE_CLOUD_MAX_TLP", raising=False)
            with pytest.raises(TLPEgressViolationError):
                mm.synthesize("APT28 targeting advisory", k=5)
        finally:
            mm.store.close()


class TestBundledCTIAliases:
    """T203: Bundled MITRE/MISP threat-actor and tool aliases with user override."""

    def test_bundled_aliases_resolve_on_fresh_install(self, tmp_path):
        resolver = AliasResolver(alias_file=str(tmp_path / "nonexistent.json"))
        resolver._typedb_available = False

        assert len(resolver.aliases["actor"]) >= 60
        assert len(resolver.aliases["tool"]) >= 15

        assert resolver.resolve("actor", "Midnight Blizzard") == "apt29"
        assert resolver.resolve("intrusion_set", "Forest Blizzard") == "apt28"
        assert resolver.resolve("threat_actor", "Hidden Cobra") == "lazarus"
        assert resolver.resolve("actor", "Wicked Panda") == "apt41"
        assert resolver.resolve("actor", "OilRig") == "apt34"
        assert resolver.resolve("actor", "Octo Tempest") == "scattered spider"
        assert resolver.resolve("actor", "ALPHV") == "blackcat"
        assert resolver.resolve("tool", "SharpHound") == "bloodhound"
        assert resolver.resolve("tool", "SecretsDump") == "impacket"

    def test_user_alias_file_overrides_bundled_table(self, tmp_path):
        override_path = tmp_path / "entity_aliases.json"
        override_path.write_text(
            json.dumps({"actor": {"midnight blizzard": "custom_apt29", "my bear": "apt99"}})
        )
        resolver = AliasResolver(alias_file=str(override_path))
        resolver._typedb_available = False

        assert resolver.resolve("actor", "Midnight Blizzard") == "custom_apt29"
        assert resolver.resolve("actor", "My Bear") == "apt99"
        # Bundled entries not overridden remain intact
        assert resolver.resolve("actor", "Hidden Cobra") == "lazarus"


class TestIOCRefangingAndExtraction:
    """T204: IOC refanging, IPv6/CIDR/ASN/YARA extraction, and RFC 1918 hub suppression."""

    def test_refang_and_extract_new_ioc_types_without_mutating_raw(self):
        raw = (
            "Beacon contacted hxxps://c2[.]evil-domain[.]org/stage2 and "
            "185[.]220[.]101[.]4 via 2606:4700:4700::1111 in 198.51.100.0/24 "
            "under AS13335. Operator email: ops[@]evil-domain[.]org. "
            'Matched yara:apt28_zebrocy_loader and rule APT28_Implant { strings: $a = "x" }. '
            "Timestamp 12:34:56 and C++ std::vector should not produce IPv6."
        )
        original_copy = str(raw)
        extractor = EntityExtractor()
        entities = extractor.extract_regex(raw)

        assert raw == original_copy
        assert set(entities["url"]) == {"https://c2.evil-domain.org/stage2"}
        assert set(entities["domain"]) == {"c2.evil-domain.org", "evil-domain.org"}
        assert "185.220.101.4" in entities["ipv4"]
        assert "2606:4700:4700::1111" in entities["ipv6"]
        assert "12:34:56" not in entities["ipv6"]
        assert "::" not in entities["ipv6"]
        assert "198.51.100.0/24" in entities["cidr"]
        assert "as13335" in entities["asn"]
        assert "ops@evil-domain.org" in entities["email"]
        assert "apt28_zebrocy_loader" in entities["yara_rule"]
        assert "apt28_implant" in entities["yara_rule"]

        # IPv4-mapped IPv6 must not truncate to bogus ::ffff:192
        mapped = extractor.extract_regex("Observed mapped address ::ffff:192.168.0.1 in logs.")
        assert "::ffff:192" not in mapped["ipv6"]

    def test_pr228_security_and_lookup_regressions(self, tmp_path, monkeypatch):
        # 1. Mistyped TLP ceiling fails closed to CLEAR (blocks GREEN/AMBER/RED)
        assert tlp_allowed("TLP:CLEAR", "TLP:TYPO") is True
        assert tlp_allowed("TLP:GREEN", "TLP:TYPO") is False
        assert tlp_allowed("TLP:RED", "TLP:TYPO") is False

        # 2. Cloud fallback provider triggers TLP egress guard even when primary is local
        from zettelforge.config import get_config
        from zettelforge.note_schema import Embedding, Semantic

        now = datetime.now(UTC).replace(tzinfo=None).isoformat()
        red_note = MemoryNote(
            id="n-red-fb",
            created_at=now,
            updated_at=now,
            content=Content(raw="secret", source_type="report", source_ref="r"),
            semantic=Semantic(context="s", keywords=[], tags=["cti"], entities=[]),
            embedding=Embedding(vector=[0.0] * 4, model="test"),
            metadata=Metadata(tlp="TLP:RED"),
        )
        cfg = get_config()
        orig_fallback = cfg.llm.fallback
        monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "local")
        monkeypatch.delenv("ZETTELFORGE_CLOUD_MAX_TLP", raising=False)
        cfg.llm.fallback = "litellm"
        try:
            with pytest.raises(TLPEgressViolationError):
                assert_tlp_cloud_egress_allowed([red_note])
        finally:
            cfg.llm.fallback = orig_fallback

        # 3. APT38 is NOT collapsed into Lazarus
        resolver = AliasResolver(alias_file=str(tmp_path / "none.json"))
        resolver._typedb_available = False
        assert resolver.resolve("actor", "APT38") == "apt38"

        # 4. Volt Typhoon (hyphenated in index) matches alias "Bronze Silhouette" + defanged IOC lookup
        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            n_vt, _ = mm.remember(
                "Volt Typhoon contacted 185[.]220[.]101[.]9 over 2606:4700:4700:0000:0000:0000:0000:1111.",
                domain="cti",
                sync=True,
            )
            assert any(n.id == n_vt.id for n in mm.recall_actor("Bronze Silhouette", k=5))
            assert any(
                n.id == n_vt.id for n in mm.recall_entity("ipv4", "185[.]220[.]101[.]9", k=5)
            )
            assert any(
                n.id == n_vt.id
                for n in mm.recall_entity("ipv6", "2606:4700:4700:0000:0000:0000:0000:1111", k=5)
            )
        finally:
            mm.store.close()

    def test_non_routable_ip_detection_and_kg_hub_suppression(self, tmp_path, monkeypatch):
        assert EntityExtractor.is_non_routable_ip("10.0.0.1") is True
        assert EntityExtractor.is_non_routable_ip("192.168.1.50") is True
        assert EntityExtractor.is_non_routable_ip("127.0.0.1") is True
        assert EntityExtractor.is_non_routable_ip("192.0.2.10") is True
        assert EntityExtractor.is_non_routable_ip("::1") is True
        assert EntityExtractor.is_non_routable_ip("185.220.101.4") is False
        assert EntityExtractor.is_non_routable_ip("2606:4700:4700::1111") is False

        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            mm.remember(
                "Host 192.168.1.50 beaconed to external C2 185.220.101.4.",
                domain="cti",
                sync=True,
            )
            assert mm.store.get_kg_node("ipv4", "185.220.101.4") is not None
            assert mm.store.get_kg_node("ipv4", "192.168.1.50") is None
        finally:
            mm.store.close()


class TestTemporalEdgeValidity:
    """T205: valid_from / valid_until / revoked enforcement in KG traversal & retrieval."""

    def test_is_edge_temporally_valid_boundaries(self):
        now = datetime.now(UTC)
        past = (now - timedelta(days=10)).isoformat()
        future = (now + timedelta(days=10)).isoformat()

        assert is_edge_temporally_valid(None) is True
        assert is_edge_temporally_valid({}) is True
        assert is_edge_temporally_valid({"revoked": True}) is False
        assert is_edge_temporally_valid({"valid_until": past}) is False
        assert is_edge_temporally_valid({"valid_from": future}) is False
        assert is_edge_temporally_valid({"valid_from": past, "valid_until": future}) is True

    def test_sqlite_and_graph_retriever_skip_revoked_and_expired_edges(self, tmp_path):
        now = datetime.now(UTC)
        past = (now - timedelta(days=5)).isoformat()
        future = (now + timedelta(days=5)).isoformat()

        backend = SQLiteBackend(db_path=str(tmp_path / "temporal.db"))
        backend.initialize()
        try:
            backend.add_kg_edge(
                "actor",
                "apt28",
                "note",
                "note-active",
                "MENTIONED_IN",
                properties={"valid_from": past, "valid_until": future},
            )
            backend.add_kg_edge(
                "actor",
                "apt28",
                "note",
                "note-expired",
                "MENTIONED_IN",
                properties={"valid_until": past},
            )
            backend.add_kg_edge(
                "actor",
                "apt28",
                "note",
                "note-revoked",
                "MENTIONED_IN",
                properties={"revoked": True},
            )

            neighbors = backend.get_kg_neighbors("actor", "apt28")
            assert [n["node"]["entity_value"] for n in neighbors] == ["note-active"]

            all_neighbors = backend.get_kg_neighbors("actor", "apt28", include_expired=True)
            assert len(all_neighbors) == 3

            paths = backend.traverse_kg("actor", "apt28", max_depth=1)
            assert len(paths) == 1
            assert paths[0][0]["to_value"] == "note-active"

            retriever = GraphRetriever(StoreGraphSource(backend))
            active_hits = retriever.retrieve_note_ids({"actor": ["apt28"]}, max_depth=1)
            assert [r.note_id for r in active_hits] == ["note-active"]

            all_hits = retriever.retrieve_note_ids(
                {"actor": ["apt28"]}, max_depth=1, include_expired_edges=True
            )
            assert {r.note_id for r in all_hits} == {"note-active", "note-expired", "note-revoked"}
        finally:
            backend.close()

    def test_jsonl_knowledge_graph_skips_expired_edges(self, tmp_path):
        past = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        kg = KnowledgeGraph(data_dir=str(tmp_path))
        kg.add_edge("actor", "apt29", "tool", "wellmess", "USES_TOOL", properties={})
        kg.add_edge(
            "actor", "apt29", "tool", "old_tool", "USES_TOOL", properties={"valid_until": past}
        )
        kg.add_edge("actor", "apt29", "tool", "bad_tool", "USES_TOOL", properties={"revoked": True})

        active_paths = kg.traverse("actor", "apt29", max_depth=1)
        assert [p[0]["to_value"] for p in active_paths] == ["wellmess"]
        assert len(kg.traverse("actor", "apt29", max_depth=1, include_expired=True)) == 3

    def test_codex_p2_graph_tlp_causal_temporal_cidr_and_entity_aug(self, tmp_path, monkeypatch):
        from zettelforge.mcp import server as mcp_server

        # 1. Non-routable CIDRs suppressed from KG hubs
        assert EntityExtractor.is_non_routable_ip("10.0.0.0/8") is True
        assert EntityExtractor.is_non_routable_ip("192.168.0.0/16") is True
        assert EntityExtractor.is_non_routable_ip("198.51.100.0/24") is True
        assert EntityExtractor.is_non_routable_ip("185.220.101.0/24") is False

        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            mm.remember(
                "Observed internal scan from 10.0.0.0/8 toward external subnet 185.220.101.0/24.",
                domain="cti",
                sync=True,
            )
            assert mm.store.get_kg_node("cidr", "10.0.0.0/8") is None
            assert mm.store.get_kg_node("cidr", "185.220.101.0/24") is not None

            # 2. Graph traversal enforces max_tlp on edges (including MCP zettelforge_graph)
            mm.remember(
                "APT28 deployed Cobalt Strike in a secret operation.",
                domain="cti",
                metadata=Metadata(domain="cti", tlp="TLP:RED"),
                sync=True,
            )
            mm.remember(
                "APT28 deployed Mimikatz in a public report.",
                domain="cti",
                metadata=Metadata(domain="cti", tlp="TLP:GREEN"),
                sync=True,
            )
            green_paths = mm.traverse_graph(
                "intrusion_set", "apt28", max_depth=1, max_tlp="TLP:GREEN"
            )
            green_targets = {p[0]["to_value"] for p in green_paths}
            assert "mimikatz" in green_targets
            assert "cobalt-strike" not in green_targets

            red_paths = mm.traverse_graph("intrusion_set", "apt28", max_depth=1, max_tlp="TLP:RED")
            red_targets = {p[0]["to_value"] for p in red_paths}
            assert {"mimikatz", "cobalt-strike"} <= red_targets

            monkeypatch.setattr(mcp_server, "_mm", mm)
            mcp_green = mcp_server.handle_tool_call(
                "zettelforge_graph",
                {
                    "type": "intrusion_set",
                    "value": "apt28",
                    "max_depth": 1,
                    "max_tlp": "TLP:GREEN",
                },
            )
            mcp_targets = {step["to"] for path in mcp_green["paths"] for step in path}
            assert "mimikatz" in mcp_targets
            assert "cobalt-strike" not in mcp_targets

            # 3. Causal graph traversals enforce temporal validity
            past = (datetime.now(UTC) - timedelta(days=3)).isoformat()
            mm.store.add_kg_edge(
                "actor",
                "apt28",
                "tool",
                "active_effect",
                "CAUSED",
                properties={"edge_type": "causal"},
            )
            mm.store.add_kg_edge(
                "actor",
                "apt28",
                "tool",
                "revoked_effect",
                "CAUSED",
                properties={"edge_type": "causal", "revoked": True},
            )
            mm.store.add_kg_edge(
                "actor",
                "apt28",
                "tool",
                "expired_effect",
                "CAUSED",
                properties={"edge_type": "causal", "valid_until": past},
            )
            fwd = mm.provenance_chain("actor", "apt28", direction="forward")
            assert [s["to_entity"] for s in fwd] == ["tool:active_effect"]

            bwd_revoked = mm.provenance_chain("tool", "revoked_effect", direction="backward")
            assert bwd_revoked == []

            # 4. Entity-augmented recall passes max_tlp so >3 RED notes do not crowd out GREEN
            for i in range(4):
                mm.remember(
                    f"Classified APT29 operation detail {i}.",
                    domain="cti",
                    metadata=Metadata(domain="cti", tlp="TLP:RED"),
                    sync=True,
                )
            green_apt29, _ = mm.remember(
                "Public APT29 advisory note.",
                domain="cti",
                metadata=Metadata(domain="cti", tlp="TLP:GREEN"),
                sync=True,
            )
            recalled = mm.recall("APT29 advisory", k=5, max_tlp="TLP:GREEN")
            assert any(n.id == green_apt29.id for n in recalled)
            assert all(n.metadata.tlp != "TLP:RED" for n in recalled)

            # 5. Note-TTL include_expired=True does NOT traverse revoked edges
            from zettelforge.note_schema import Embedding, Semantic

            now_iso = datetime.now(UTC).replace(tzinfo=None).isoformat()
            revoked_note = MemoryNote(
                id="note-only-via-revoked-edge",
                created_at=now_iso,
                updated_at=now_iso,
                content=Content(
                    raw="Target reachable only through revoked graph edge.",
                    source_type="report",
                    source_ref="test",
                ),
                semantic=Semantic(context="isolated", keywords=[], tags=["cti"], entities=[]),
                embedding=Embedding(vector=[0.0] * 4, model="test"),
                metadata=Metadata(domain="cti", tlp="TLP:CLEAR"),
            )
            mm.store.write_note(revoked_note)
            mm.store.add_kg_edge(
                "intrusion_set",
                "lazarus",
                "note",
                revoked_note.id,
                "MENTIONED_IN",
                properties={"revoked": True},
            )
            recalled_with_ttl = mm.recall("Lazarus", k=5, include_expired=True)
            assert all(n.id != revoked_note.id for n in recalled_with_ttl)
        finally:
            mm.store.close()
