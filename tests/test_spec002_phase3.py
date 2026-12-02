"""Spec 002 Phase 3 tests: SQLite FTS5 BM25, 3-way fusion, enrichment replay, and citation grounding."""

from __future__ import annotations

from datetime import UTC, datetime

from zettelforge.blended_retriever import BlendedRetriever
from zettelforge.enrichment_ledger import EnrichmentJobRecord
from zettelforge.memory_manager import MemoryManager
from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
from zettelforge.sqlite_backend import SQLiteBackend
from zettelforge.synthesis_validator import SynthesisValidator


def _make_note(
    note_id: str,
    raw: str,
    *,
    domain: str = "cti",
    memory_tier: str = "warm",
    salience: float = 0.5,
) -> MemoryNote:
    now = datetime.now(UTC).replace(tzinfo=None).isoformat()
    return MemoryNote(
        id=note_id,
        created_at=now,
        updated_at=now,
        content=Content(raw=raw, source_type="report", source_ref=f"ref-{note_id}"),
        semantic=Semantic(context=raw[:80], keywords=[], tags=[domain], entities=[]),
        embedding=Embedding(vector=[0.1, 0.2, 0.3, 0.4], model="test"),
        metadata=Metadata(
            domain=domain,
            memory_tier=memory_tier,
            salience_score=salience,
        ),
    )


class TestSQLiteFTS5BM25:
    """T301: CTI-friendly FTS5 virtual table, BM25 ranking, sync, and backfill."""

    def test_fts5_finds_exact_cti_artifacts_and_syncs_crud(self, tmp_path):
        db_path = str(tmp_path / "fts.db")
        backend = SQLiteBackend(db_path=db_path)
        backend.initialize()
        try:
            assert backend.health_check()["fts5_enabled"] is True

            n_mutex = _make_note(
                "n-mutex",
                r"Implant creates mutex Global\CobaltMutex_9f2 and drops svchost_dropper.exe",
            )
            n_reg = _make_note(
                "n-reg",
                r"Persistence via HKLM\Software\Microsoft\Windows\CurrentVersion\Run --silent-boot",
            )
            n_other = _make_note(
                "n-other",
                "Quarterly executive briefing on cloud security posture.",
                domain="general",
            )
            backend.write_note(n_mutex)
            backend.write_note(n_reg)
            backend.write_note(n_other)

            # Exact mutex lookup
            mutex_hits = backend.search_lexical(r"Global\CobaltMutex_9f2", domain="cti", k=5)
            assert [n.id for n, _ in mutex_hits] == ["n-mutex"]
            assert mutex_hits[0][1] > 0.0

            # Registry path + CLI flag lookup
            reg_hits = backend.search_lexical(
                r"HKLM\Software\Microsoft\Windows\CurrentVersion\Run --silent-boot", k=5
            )
            assert reg_hits[0][0].id == "n-reg"

            # Special FTS5 operator characters never crash
            weird_hits = backend.search_lexical('NOT OR "unbalanced -flag *wild :colon', k=5)
            assert isinstance(weird_hits, list)

            # Rewrite updates FTS5 content
            n_mutex.content.raw = "Updated artifact: mutex Global\\RenamedMutex_001"
            n_mutex.semantic.context = "Updated artifact: mutex Global\\RenamedMutex_001"
            backend.rewrite_note(n_mutex)
            assert backend.search_lexical(r"Global\CobaltMutex_9f2") == []
            assert [n.id for n, _ in backend.search_lexical(r"Global\RenamedMutex_001")] == [
                "n-mutex"
            ]

            # Delete removes from FTS5
            assert backend.delete_note("n-mutex") is True
            assert backend.search_lexical(r"Global\RenamedMutex_001") == []
        finally:
            backend.close()

    def test_fts5_backfills_preexisting_notes_on_reopen(self, tmp_path):
        db_path = str(tmp_path / "backfill.db")
        backend = SQLiteBackend(db_path=db_path)
        backend.initialize()
        backend.write_note(_make_note("n-pre", "Legacy artifact NamedPipe_XYZ_77"))
        # Simulate pre-FTS5 database by emptying notes_fts
        with backend._write_lock:
            backend._conn.execute("DELETE FROM notes_fts")
            backend._conn.commit()
        backend.close()

        reopened = SQLiteBackend(db_path=db_path)
        reopened.initialize()
        try:
            hits = reopened.search_lexical("NamedPipe_XYZ_77", k=5)
            assert [n.id for n, _ in hits] == ["n-pre"]
        finally:
            reopened.close()


class TestThreeWayBlendedRetrieval:
    """T302: 3-way fusion (vector + graph + lexical BM25) in BlendedRetriever and recall()."""

    def test_blend_and_blend_rrf_fuse_lexical_bm25_and_skip_frozen(self):
        n_vec_only = _make_note("n-vec", "Vector match")
        n_both = _make_note("n-both", "Vector + BM25 match")
        n_lex_only = _make_note("n-lex", "Exact mutex Global\\Unique_99")
        n_frozen = _make_note("n-frozen", "Frozen exact match", memory_tier="frozen")

        retriever = BlendedRetriever()
        policy = {"vector": 0.5, "graph": 0.2, "lexical": 0.4}

        ranked = retriever.blend(
            vector_results=[(n_vec_only, 0.8), (n_both, 0.8)],
            graph_results=[],
            policy=policy,
            note_lookup=lambda _: None,
            k=5,
            lexical_results=[(n_both, 5.0), (n_lex_only, 4.0), (n_frozen, 10.0)],
        )
        ranked_ids = [n.id for n in ranked]
        assert "n-frozen" not in ranked_ids
        assert ranked_ids[0] == "n-both"
        assert "n-lex" in ranked_ids

        rrf_ranked = retriever.blend_rrf(
            vector_results=[(n_vec_only, 0.8), (n_both, 0.8)],
            graph_results=[],
            note_lookup=lambda _: None,
            k=5,
            lexical_results=[(n_both, 5.0), (n_lex_only, 4.0), (n_frozen, 10.0)],
        )
        rrf_ids = [n.id for n in rrf_ranked]
        assert "n-frozen" not in rrf_ids
        assert rrf_ids[0] == "n-both"
        assert "n-lex" in rrf_ids

    def test_memory_manager_recall_surfaces_exact_cti_mutex_via_fts5(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            target, _ = mm.remember(
                r"Backdoor initializes mutex Global\DarkComet_7741 before beacon check-in.",
                domain="cti",
                sync=True,
            )
            mm.remember(
                "Routine firewall maintenance window scheduled for Friday evening.",
                domain="cti",
                sync=True,
            )
            recalled = mm.recall(r"Global\DarkComet_7741", domain="cti", k=3)
            assert recalled
            assert recalled[0].id == target.id
        finally:
            mm.store.close()


class TestEnrichmentStartupReplayAndStats:
    """T303: Startup replay of orphaned queued/running jobs and get_stats() ledger health."""

    def test_startup_replays_orphans_dead_letters_exhausted_and_exposes_stats(
        self, tmp_path, monkeypatch
    ):
        from zettelforge.config import get_config

        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
        monkeypatch.setattr(get_config().enrichment, "enabled", True)

        db_path = str(tmp_path / "zettelforge.db")
        backend = SQLiteBackend(db_path=db_path)
        backend.initialize()
        note = _make_note("note-orphan-1", "APT28 uses Zebrocy loader in phishing campaigns.")
        backend.write_note(note)

        # 1. Orphaned running job with attempt_count=1 -> should replay on startup
        j_replay = EnrichmentJobRecord(
            job_id="job-replay-1",
            note_id=note.id,
            job_type="llm_ner",
            state="running",
            attempt_count=1,
            created_at=datetime.now(UTC).isoformat(),
            domain="cti",
            content_len=len(note.content.raw),
        )
        # 2. Exhausted running job with attempt_count=3 -> should dead_letter on startup
        j_dead = EnrichmentJobRecord(
            job_id="job-dead-2",
            note_id=note.id,
            job_type="causal_extraction",
            state="running",
            attempt_count=3,
            created_at=datetime.now(UTC).isoformat(),
            domain="cti",
            content_len=len(note.content.raw),
        )
        # 3. Queued job for a missing/deleted note -> should cancel on startup
        j_missing = EnrichmentJobRecord(
            job_id="job-missing-3",
            note_id="note-does-not-exist",
            job_type="causal_extraction",
            state="queued",
            attempt_count=0,
            created_at=datetime.now(UTC).isoformat(),
            domain="cti",
            content_len=10,
        )
        backend.create_enrichment_job(j_replay)
        backend.create_enrichment_job(j_dead)
        backend.create_enrichment_job(j_missing)
        backend.close()

        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            assert mm.flush(timeout=10.0) is True

            jobs = {j["job_id"]: j for j in mm.store.list_enrichment_jobs(limit=20)}
            assert jobs["job-dead-2"]["state"] == "dead_lettered"
            assert jobs["job-dead-2"]["last_error_code"] == "max_attempts_exceeded"
            assert jobs["job-missing-3"]["state"] == "cancelled"
            assert jobs["job-missing-3"]["last_error_code"] == "note_missing"
            assert jobs["job-replay-1"]["state"] in ("succeeded", "failed")
            assert jobs["job-replay-1"]["attempt_count"] >= 2

            stats = mm.get_stats()
            assert "enrichment_ledger" in stats
            assert stats["enrichment_ledger"].get("dead_lettered", 0) >= 1
            assert stats["enrichment_ledger"].get("cancelled", 0) >= 1
            assert stats["enrichment_queue_depth"] == 0
        finally:
            mm.store.close()


class TestSynthesisCitationVerification:
    """T304: Strict citation grounding in SynthesisValidator."""

    def test_grounded_citations_pass_and_fabricated_citations_fail(self):
        validator = SynthesisValidator()

        grounded_response = {
            "synthesis": {
                "answer": "APT28 used Cobalt Strike [note_1].",
                "confidence": 0.85,
                "sources": ["note_1"],
            },
            "sources": [{"note_id": "note_1", "tier": "A"}],
        }
        ok, errors = validator.validate_response(
            grounded_response, retrieved_note_ids={"note_1", "note_2"}
        )
        assert ok is True
        assert errors == []

        fabricated_response = {
            "synthesis": {
                "answer": "APT28 used PhantomTool [note_fake_999].",
                "confidence": 0.9,
                "sources": ["note_1", "note_fake_999"],
            },
            "sources": [{"note_id": "note_1", "tier": "A"}],
        }
        is_grounded, bad_ids = validator.verify_citations(
            fabricated_response, retrieved_note_ids={"note_1"}
        )
        assert is_grounded is False
        assert bad_ids == ["note_fake_999"]

        ok2, errors2 = validator.validate_response(
            fabricated_response, retrieved_note_ids={"note_1"}
        )
        assert ok2 is False
        assert any("fabricated citation: note_fake_999" in e for e in errors2)

        # Also catches tampered response['sources'] when retrieved_note_ids is supplied
        tampered_sources = {
            "synthesis": {"answer": "Answer", "confidence": 0.8, "sources": ["note_1"]},
            "sources": [{"note_id": "note_1"}, {"note_id": "note_injected"}],
        }
        is_grounded3, bad_ids3 = validator.verify_citations(
            tampered_sources, retrieved_note_ids={"note_1"}
        )
        assert is_grounded3 is False
        assert bad_ids3 == ["note_injected"]


class TestDevinPR229Regressions:
    """Regression coverage for Devin Review findings on PR #229."""

    def test_fts_sentence_ending_artifact_and_o1_rowid_map(self, tmp_path):
        db_path = str(tmp_path / "fts_norm.db")
        backend = SQLiteBackend(db_path=db_path)
        backend.initialize()
        try:
            # Artifact appears ONLY at the end of a sentence with trailing period
            note = _make_note(
                "n-sentence-end",
                r"The process created Global\Mutex_1.",
            )
            note.semantic.context = "mutex creation event"
            backend.write_note(note)

            # Both bare and period-suffixed queries must match
            bare_hits = backend.search_lexical(r"Global\Mutex_1", k=5)
            assert [n.id for n, _ in bare_hits] == ["n-sentence-end"]
            punct_hits = backend.search_lexical(r"Global\Mutex_1.", k=5)
            assert [n.id for n, _ in punct_hits] == ["n-sentence-end"]

            # Verify O(1) notes_fts_map preserves stable rowid across rewrites
            with backend._write_lock:
                orig_rowid = backend._conn.execute(
                    "SELECT fts_rowid FROM notes_fts_map WHERE note_id = ?",
                    (note.id,),
                ).fetchone()[0]
            note.content.raw = r"Updated implant dropped svchost_dropper.exe."
            backend.rewrite_note(note)
            with backend._write_lock:
                new_rowid = backend._conn.execute(
                    "SELECT fts_rowid FROM notes_fts_map WHERE note_id = ?",
                    (note.id,),
                ).fetchone()[0]
            assert new_rowid == orig_rowid
            assert [n.id for n, _ in backend.search_lexical("svchost_dropper.exe", k=5)] == [
                "n-sentence-end"
            ]

            assert backend.delete_note(note.id) is True
            with backend._write_lock:
                remaining = backend._conn.execute(
                    "SELECT count(*) FROM notes_fts_map WHERE note_id = ?",
                    (note.id,),
                ).fetchone()[0]
            assert remaining == 0
        finally:
            backend.close()

    def test_concurrent_managers_do_not_duplicate_active_enrichment_jobs(
        self, tmp_path, monkeypatch
    ):
        from zettelforge.config import get_config

        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
        monkeypatch.setattr(get_config().enrichment, "enabled", True)

        mm1 = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            note = _make_note("note-owned-live", "APT28 active job test.")
            mm1.store.write_note(note)
            live_job = EnrichmentJobRecord(
                job_id="job-live-owned",
                note_id=note.id,
                job_type="llm_ner",
                state="running",
                attempt_count=1,
                created_at=datetime.now(UTC).isoformat(),
                domain="cti",
                content_len=len(note.content.raw),
            )
            mm1.store.create_enrichment_job(live_job, owner_id=mm1._worker_id)

            # Opening a second manager against the same DB must NOT steal mm1's active job
            mm2 = MemoryManager(
                jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
            )
            try:
                assert mm2.flush(timeout=5.0) is True
                jobs = {j["job_id"]: j for j in mm2.store.list_enrichment_jobs(limit=20)}
                assert jobs["job-live-owned"]["owner_id"] == mm1._worker_id
                assert jobs["job-live-owned"]["attempt_count"] == 1
                assert jobs["job-live-owned"]["state"] == "running"
            finally:
                mm2.store.close()
        finally:
            mm1.store.close()

    def test_paged_crash_recovery_drains_backlog_larger_than_one_page(self, tmp_path, monkeypatch):
        from zettelforge.config import get_config

        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        monkeypatch.setenv("ZETTELFORGE_LLM_PROVIDER", "mock")
        monkeypatch.setattr(get_config().enrichment, "enabled", True)

        db_path = str(tmp_path / "zettelforge.db")
        backend = SQLiteBackend(db_path=db_path)
        backend.initialize()
        note = _make_note("note-backlog-1", "Short general note.", domain="general")
        backend.write_note(note)

        # Seed 230 abandoned queued jobs (> default page size 200)
        total_jobs = 230
        now_iso = datetime.now(UTC).isoformat()
        for i in range(total_jobs):
            backend.create_enrichment_job(
                EnrichmentJobRecord(
                    job_id=f"job-backlog-{i:03d}",
                    note_id=note.id,
                    job_type="causal_extraction",
                    state="queued",
                    attempt_count=0,
                    created_at=now_iso,
                    domain="general",
                    content_len=10,
                )
            )
        backend.close()

        mm = MemoryManager(
            jsonl_path=str(tmp_path / "notes.jsonl"), lance_path=str(tmp_path / "lance")
        )
        try:
            assert mm.flush(timeout=15.0) is True
            counts = mm.store.count_enrichment_jobs_by_state()
            assert counts.get("queued", 0) == 0
            assert counts.get("running", 0) == 0
            assert counts.get("succeeded", 0) == total_jobs
        finally:
            mm.store.close()

    def test_codex_p2_inline_citations_enrichment_switch_and_lexical_fallback(
        self, tmp_path, monkeypatch
    ):
        import time

        from zettelforge.config import get_config

        # 1. Inline fabricated citation [note_fake] inside synthesis.answer is caught
        validator = SynthesisValidator()
        inline_fabricated = {
            "synthesis": {
                "answer": "APT28 used Cobalt Strike [note_1] and Phantom [note_fake_inline].",
                "confidence": 0.9,
                "sources": ["note_1"],
            },
            "sources": [{"note_id": "note_1", "tier": "A"}],
        }
        is_grounded, bad_ids = validator.verify_citations(
            inline_fabricated, retrieved_note_ids={"note_1"}
        )
        assert is_grounded is False
        assert bad_ids == ["note_fake_inline"]

        # 2. Enrichment off-switch prevents startup orphan replay
        monkeypatch.setenv("ZETTELFORGE_BACKEND", "sqlite")
        db_path = str(tmp_path / "disabled" / "zettelforge.db")
        backend = SQLiteBackend(db_path=db_path)
        backend.initialize()
        note = _make_note("note-off-1", "APT28 uses Zebrocy.")
        backend.write_note(note)
        backend.create_enrichment_job(
            EnrichmentJobRecord(
                job_id="job-off-1",
                note_id=note.id,
                job_type="llm_ner",
                state="queued",
                attempt_count=0,
                created_at=datetime.now(UTC).isoformat(),
                domain="cti",
                content_len=20,
            )
        )
        backend.close()

        cfg = get_config()
        orig_enabled = cfg.enrichment.enabled
        cfg.enrichment.enabled = False
        try:
            mm_off = MemoryManager(
                jsonl_path=str(tmp_path / "disabled" / "notes.jsonl"),
                lance_path=str(tmp_path / "disabled" / "lance"),
            )
            try:
                assert mm_off.flush(timeout=5.0) is True
                jobs = {j["job_id"]: j for j in mm_off.store.list_enrichment_jobs(limit=10)}
                assert jobs["job-off-1"]["state"] == "queued"
                assert jobs["job-off-1"]["attempt_count"] == 0
            finally:
                mm_off.store.close()
        finally:
            cfg.enrichment.enabled = orig_enabled

        # 3. Lexical FTS5 fallback works when vector retrieval raises or stalls past timeout
        mm_fb = MemoryManager(
            jsonl_path=str(tmp_path / "fb" / "notes.jsonl"),
            lance_path=str(tmp_path / "fb" / "lance"),
        )
        try:
            target = _make_note(
                "note-fts-fallback",
                r"Implant uses unique mutex Global\FallbackMutex_881.",
                domain="cti",
            )
            target.metadata.tlp = "TLP:GREEN"
            secret = _make_note(
                "note-fts-secret",
                r"Classified note on Global\FallbackMutex_881.",
                domain="cti",
            )
            secret.metadata.tlp = "TLP:RED"
            mm_fb.store.write_note(target)
            mm_fb.store.write_note(secret)

            # Vector error fallback
            monkeypatch.setattr(
                mm_fb.retriever,
                "retrieve",
                lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("embedder down")),
            )
            err_hits = mm_fb.recall(r"Global\FallbackMutex_881", k=5, max_tlp="TLP:GREEN")
            assert [n.id for n in err_hits] == ["note-fts-fallback"]

            # Vector stall / timeout fallback
            orig_timeout = cfg.governance.limits.recall_timeout_seconds
            cfg.governance.limits.recall_timeout_seconds = 0.05
            monkeypatch.setattr(
                mm_fb.retriever,
                "retrieve",
                lambda *a, **kw: (time.sleep(0.3), [])[1],
            )
            try:
                to_hits = mm_fb.recall(r"Global\FallbackMutex_881", k=5, max_tlp="TLP:GREEN")
                assert [n.id for n in to_hits] == ["note-fts-fallback"]
            finally:
                cfg.governance.limits.recall_timeout_seconds = orig_timeout
        finally:
            mm_fb.store.close()
