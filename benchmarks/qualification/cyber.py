"""Frozen CyberThreat-Eval technique-to-article retrieval proxy."""

import argparse
import json
import re
import shutil
import sqlite3
import statistics
import time
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from hashlib import sha256
from pathlib import Path

from .common import avg, compare, fetch, ranking, runtime, timing, write_result


def phase_profile(root):
    """Use only aggregated durations from the measured build's local events."""
    measurements = []
    path = root / "logs" / "zettelforge.log"
    if not path.exists():
        return {"status": "unverified"}
    for logfile in path.parent.glob("zettelforge.log*"):
        with logfile.open(encoding="utf-8") as lines:
            for line in lines:
                if "phase_timings_ms" in line:
                    event = json.loads(line)
                    measurements.append(
                        {**event["phase_timings_ms"], "total": event["duration_ms"]}
                    )
    if not measurements:
        return {"status": "unverified"}
    return {
        "status": "measured",
        "events": len(measurements),
        "times": {
            key: {
                **timing([r[key] for r in measurements]),
                "mean_ms": round(statistics.fmean(r[key] for r in measurements), 3),
            }
            for key in measurements[0]
        },
    }


BASE = "https://raw.githubusercontent.com/xschen-beb/CyberThreat-Eval/246ad43caddb33689fef3d8db5093d54b48b5dc5/"
TTP = "stage3_ti_drafting/ttp/data/100-days-articles.json"
TRIAGE = "stage1_triage/priority/data/0314-articles.json"
HASHES = {
    TTP: "0233a48378cea698374c590dd947d61facd8c6958c7a0481d01ac01f32bbf3cf",
    TRIAGE: "b600c41da17dc02ebe3cb5fcba0bfed931a184c929ed911aa8dea9b71a6e9e8d",
}
MODES = ("fts", "cosine", "hybrid", "reranked")
LIMITS = (
    "Derived queries and known positives only. FTS5 returns notes and cosine returns IDs. "
    "Neither component runs the manager policy and access pipeline. One warm ordered pass "
    "per arm. Top ten notes collapsed to sources without backfilling."
)


def prepare(rows):
    bodies, names, labels = {}, {}, {}
    positives = defaultdict(set)
    for row in rows:
        body = row["content"].strip()
        if not body:
            raise ValueError("Empty article")
        ref = sha256(body.encode()).hexdigest()
        bodies[ref] = body
        seen = set()
        for label in row["ttps"]:
            key, name = label.split(" - ", 1)
            if not re.fullmatch(r"T\d{4}(?:\.\d{3})?", key) or not name.strip():
                raise ValueError("Invalid label")
            if names.setdefault(key, name.strip()) != name.strip():
                raise ValueError("Inconsistent technique name")
            positives[key].add(ref)
            seen.add(key)
        if labels.setdefault(ref, seen) != seen:
            raise ValueError("Conflicting annotations for identical text")
    return bodies, names, positives


def rank_sources(mm, table, mode, query, lookup):
    if mode == "fts":
        notes = [n for n, _ in mm.store.search_lexical(query, domain="cti", k=10)]
    elif mode == "cosine":
        from zettelforge.vector_memory import get_embedding

        vector = get_embedding(query)
        if not vector:
            raise RuntimeError("Missing query embedding")
        rows = table.search(vector).distance_type("cosine").select(["id"]).limit(10).to_list()
        return [lookup[r["id"]] for r in rows]
    else:
        notes = mm.recall(query, domain="cti", k=32 if mode == "wider" else 10)[:10]
    return [lookup[n.id] for n in notes]


def summarize(rows):
    result = {}
    for group, keys in (
        ("all", rows),
        ("one", [k for k, v in rows.items() if v[0] == 1]),
        ("two_to_four", [k for k, v in rows.items() if 2 <= v[0] < 5]),
        ("five_plus", [k for k, v in rows.items() if v[0] >= 5]),
    ):
        if keys:
            result[group] = {
                **avg([rows[k][1] for k in keys]),
                **timing([rows[k][2] for k in keys]),
            }
    return result


def verify_text(notes, bodies):
    """Verify ordered readback up to the whitespace normalized by sentence packing."""
    grouped = defaultdict(dict)
    for note in notes:
        ref, _, number = note.content.source_ref.partition("#c")
        i = int(number or 0)
        if i in grouped[ref]:
            raise ValueError("Duplicate chunk")
        grouped[ref][i] = note.content.raw
    if grouped.keys() != bodies.keys():
        raise ValueError("Incomplete source set")
    for ref, parts in grouped.items():
        if (
            sorted(parts) != list(range(len(parts)))
            or " ".join(parts[i] for i in range(len(parts))).split() != bodies[ref].split()
        ):
            raise ValueError("Source text mismatch")


def restore(checkpoint, root):
    """Copy only local benchmark indexes. Never score in the original store."""
    (root / "ingest").mkdir()
    db = checkpoint / "ingest" / "zettelforge.db"
    with (
        closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(root / "ingest" / db.name)) as dest,
    ):
        source.backup(dest)
    shutil.copytree(checkpoint / "vectors", root / "vectors")
    shutil.copyfile(checkpoint / "entity_index.json", root / "entity_index.json")


def run(data, chunk_size=0, *, probe=False, checkpoint=None):
    files = {
        p: json.loads(fetch(data, p.split("/")[-1], BASE + p, digest).read_bytes())
        for p, digest in HASHES.items()
    }
    bodies, names, gold = prepare(files[TTP])
    if (len(bodies), len(gold), sum(map(len, gold.values()))) != (182, 306, 1511):
        raise ValueError("Unexpected label projection")
    out = {
        "track": "cyber",
        "source": BASE,
        "sha256": HASHES,
        "license": "MIT per dataset card",
        "command": f"python -m benchmarks.qualification.cyber --data DATA/cyber --chunk-size {chunk_size} --output OUT.json"
        + (" --probe" if probe else ""),
        "triage_audit_only": {
            "rows": len(files[TRIAGE]),
            "scores": dict(Counter(str(r["score"]) for r in files[TRIAGE])),
        },
        "queries_per_form": len(gold),
        "known_pairs": sum(map(len, gold.values())),
        "limits": LIMITS,
        "chunk_size": chunk_size,
        "metrics": {},
        "paired": {},
    }
    if probe:
        out["track"] = "cyber_probe"
        out["experiment"] = (
            "Exploratory. Increase manager k and reranking depth to 32, then display ten. Compare technique name with ID plus name. Each arm has a separate copy of the same index."
        )
    with runtime() as (root, meta), ExitStack() as cleanup:
        from zettelforge import MemoryManager
        from zettelforge.config import get_config
        from zettelforge.governance_validator import GovernanceViolationError
        from zettelforge.memory_manager import _get_reranker
        from zettelforge.prompt_injection_guard import PromptInjectionError
        from zettelforge.vector_memory import reset_embedding_cache_for_tests

        out["runtime"] = meta

        def manager(path):
            path.mkdir(exist_ok=True)
            return MemoryManager(str(path / "notes.jsonl"), str(root / "vectors"))

        if checkpoint:
            restore(checkpoint, root)
        mm = manager(root / "ingest")
        cleanup.callback(mm.store.close)
        cleanup.callback(mm.indexer._flush_sync)
        started = time.perf_counter()
        rejects = Counter()
        for ref, body in [] if checkpoint else sorted(bodies.items()):
            try:
                kwargs = dict(source_type="threat_report", domain="cti", source_ref=ref)
                if chunk_size:
                    mm.remember_chunked(body, chunk_size=chunk_size, **kwargs)
                else:
                    mm.remember(body, **kwargs)
            except (PromptInjectionError, GovernanceViolationError) as exc:
                rejects[type(exc).__name__] += 1
        mm.flush()
        mm.indexer._flush_sync()
        ingest_seconds = time.perf_counter() - started
        notes = list(mm.store.iterate_notes())
        lookup = {n.id: re.sub(r"#c\d+$", "", n.content.source_ref) for n in notes}
        if (
            not set(lookup.values()) <= bodies.keys()
            or not notes
            or not all(n.embedding.vector for n in notes)
        ):
            raise RuntimeError("Invalid note identity or embedding")
        table = mm._lance_store.lancedb.open_table("notes_cti")
        table.checkout_latest()
        vector_ids = table.to_arrow().column("id").to_pylist()
        lexical_ids = [r[0] for r in mm.store._conn.execute("SELECT note_id FROM notes_fts")]
        if not mm.store._fts_available or any(
            Counter(ids) != Counter(lookup.keys()) for ids in (vector_ids, lexical_ids)
        ):
            raise RuntimeError(
                f"Index mismatch for {len(notes)} notes, {len(vector_ids)} vectors, {len(lexical_ids)} lexical rows"
            )
        if not rejects:
            verify_text(notes, bodies)
        out["ingestion"] = {
            "source_count": len(bodies),
            "stored_sources": len(set(lookup.values())),
            "notes": len(notes),
            "failed_writes_by_type": dict(rejects),
            "body_chars": sum(map(len, bodies.values())),
            "notes_over_1000_chars": sum(len(n.content.raw) > 1000 for n in notes),
            "notes_over_256_chars": sum(len(n.content.raw) > 256 for n in notes),
            "seconds": None if checkpoint else round(ingest_seconds, 3),
        }
        cfg = get_config().retrieval
        if chunk_size:
            out["ingestion"]["phase_profile"] = phase_profile(checkpoint or root)
        if checkpoint:
            if len(notes) != 1509 or out["ingestion"]["phase_profile"].get("events") != len(notes):
                raise RuntimeError("Expected all 1,509 passage writes and timing records")
            out["ingestion"]["resumed"] = True
            out["ingestion"]["verification"] = (
                "Source text verified after whitespace normalization. Exact SQLite, FTS5 and LanceDB note IDs. Ingestion wall timer unavailable after restart."
            )
        out["runtime"].update(rerank_k=cfg.rerank_max_candidates, rerank_chars=cfg.rerank_doc_chars)
        # Fail if the production reranker is unavailable instead of reporting fallback as reranking.
        if not list(_get_reranker().rerank("warm up", ["first", "second"])):
            raise RuntimeError("No reranker")
        forms = ("name", "combined") if probe else ("id", "name")
        modes = ("fts", "reranked", "wider") if probe else MODES
        default_head = cfg.rerank_max_candidates
        all_scores = {}
        for kind in forms:
            scores = {}
            all_scores[kind] = scores
            out["metrics"][kind] = {}
            for mode in modes:
                directory = root / (mode + "_" + kind)
                directory.mkdir()
                with closing(sqlite3.connect(directory / "zettelforge.db")) as dest:
                    mm.store._conn.backup(dest)
                worker = manager(directory)
                cfg.rerank_enabled = mode in {"reranked", "wider"}
                cfg.rerank_max_candidates = 32 if mode == "wider" else default_head
                reset_embedding_cache_for_tests()
                try:
                    rank_sources(worker, table, mode, "benchmark warmup", lookup)
                    scored = {}
                    for key in sorted(gold):
                        query = key if kind == "id" else names[key]
                        if kind == "combined":
                            query = key + " " + names[key]
                        start = time.perf_counter()
                        ids = rank_sources(worker, table, mode, query, lookup)
                        elapsed = (time.perf_counter() - start) * 1000
                        scored[key] = (len(gold[key]), ranking(ids, gold[key]), elapsed)
                    out["metrics"][kind][mode] = summarize(scored)
                    scores[mode] = [v[1] for v in scored.values()]
                finally:
                    worker.indexer._flush_sync()
                    worker.store.close()
            out["paired"][kind] = {
                f"{a}_to_{b}": {
                    k: compare(scores[a], scores[b], k)
                    for k in ("recall5", "recall10", "mrr10", "hit1")
                }
                for a, b in (
                    (("fts", "reranked"), ("reranked", "wider"))
                    if probe
                    else (("fts", "hybrid"), ("cosine", "hybrid"), ("hybrid", "reranked"))
                )
            }
        out["paired"][forms[0] + "_to_" + forms[1]] = {
            mode: {
                k: compare(all_scores[forms[0]][mode], all_scores[forms[1]][mode], k)
                for k in ("recall5", "recall10", "mrr10", "hit1")
            }
            for mode in modes
        }
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--chunk-size", type=int, default=0)
    parser.add_argument(
        "--resume-from", type=Path, help="Local trusted completed 1,000-character benchmark index"
    )
    parser.add_argument(
        "--probe", action="store_true", help="Test combined queries and a wider rerank pool"
    )
    args = parser.parse_args()
    if args.chunk_size < 0:
        parser.error("Invalid chunk size")
    if args.resume_from and (args.chunk_size != 1000 or args.probe):
        parser.error("Resume is reserved for the 1,000-character passage study")
    write_result(
        args.output, run(args.data, args.chunk_size, probe=args.probe, checkpoint=args.resume_from)
    )
