"""CTIConnect supplied-source retention. Run in a dedicated Python process."""

import argparse
import json
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from statistics import mean

from .common import fetch, runtime, write_result

REVISION = "554797d69a51147f1f98fad7198cb2d2b183d0e9"
BASE = f"https://raw.githubusercontent.com/peng-gao-lab/CTIConnect/{REVISION}/"
FILES = {
    "corpus_reports/preprocessed_reports.jsonl": "0c9d70a2a997b76782c1947584a7fde2c898a3de94d8c66b1af24ddf6477b430",
    "data/multi_doc_synthesis/csc.jsonl": "4b6b58cd78355da308a7531c0a72f1003143f4c04e9fff5831f696ce234283e7",
    "data/multi_doc_synthesis/mla.jsonl": "74c58883ff578b0d26b3ec1f2511392d39e2a1c315b480a21fe84d3700d780eb",
    "data/multi_doc_synthesis/tap.jsonl": "ed97452acb273063569baa6f6f10c535d99a4591543b8ad1a7d4bd7fb851b09c",
}


def arguments(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def save(output, adapter, results):
    results.setdefault("status", "measured")
    results["command"] = (
        f"python -m benchmarks.qualification.{adapter} --data ../spec004-data/{adapter} "
        f"--output ../results/{adapter}.json"
    )
    write_result(output, results)


@contextmanager
def isolated():
    """No real user memory, network LLM, or shared note collection."""
    with runtime() as (root, meta):
        from zettelforge.config import get_config

        cfg = get_config()
        cfg.retrieval.rerank_enabled = False
        cfg.embedding.threads = 2
        yield (
            root,
            {
                **meta,
                "backend": "sqlite",
                "reranker": None,
                "rerank_threads": None,
                "embedding_provider": "fastembed",
                "embedding_threads": 2,
                "llm": "mock",
                "enrichment": False,
            },
        )


@contextmanager
def manager(path):
    from zettelforge import MemoryManager

    path.mkdir(exist_ok=True)
    mm = MemoryManager(jsonl_path=str(path / "notes.jsonl"), lance_path=str(path / "vectors"))
    try:
        yield mm
    finally:
        mm.flush()
        mm.indexer._flush_sync()
        mm.store.close()


def collect(reports, tasks):
    """Only context text, question and report references cross this boundary."""
    corpus = {}
    for row in reports:
        key = str(row["id"])
        if key in corpus or not row["preprocessed"].strip():
            raise ValueError("Duplicate or empty report")
        corpus[key] = row["preprocessed"].strip()
    grouped = defaultdict(list)
    for task, rows in tasks.items():
        for row in rows:
            refs = tuple(sorted({str(i).removeprefix("BLOG-") for i in row["source"]["blog_ids"]}))
            if len(refs) < 2 or not set(refs) <= corpus.keys():
                raise ValueError("Missing CTIConnect report")
            grouped[refs].append((task, row["question"]))
    return corpus, grouped


def retention(refs, sources):
    returned = {str(s["source_ref"]) for s in sources}
    relevant = set(refs)
    return len(returned & relevant) / len(relevant), len(returned - relevant)


def evaluate(corpus, groups):
    totals = Counter()
    by_task = defaultdict(list)
    cluster_scores = []
    with isolated() as (root, config):
        from zettelforge.governance_validator import GovernanceViolationError
        from zettelforge.prompt_injection_guard import PromptInjectionError
        from zettelforge.synthesis_generator import get_synthesis_generator

        for index, (refs, queries) in enumerate(sorted(groups.items())):
            scores = []
            # Each question is conditional on a small supplied set. Giving the
            # model an unqualified prompt against all 321 reports conflates
            # identical strings with mutually different missing context.
            with manager(root / str(index)) as mm:
                for key in refs:
                    totals["requested_report_instances"] += 1
                    try:
                        note, _ = mm.remember(
                            corpus[key], domain="cti", source_type="report", source_ref=key
                        )
                    except (PromptInjectionError, GovernanceViolationError):
                        totals["guarded_reports"] += 1
                        continue
                    if not note.embedding.vector:
                        raise RuntimeError("Fastembed unavailable")
                    context = get_synthesis_generator()._build_context([note])
                    totals["complete_body_in_context"] += int(note.content.raw in context)
                    totals["stored_report_instances"] += 1
                if mm.store.count_notes() > len(refs):
                    raise RuntimeError("Candidate store is not isolated")
                for task, query in queries:
                    try:
                        sources = mm.synthesize(query, k=10)["sources"]
                    except (PromptInjectionError, GovernanceViolationError):
                        totals["guarded_queries"] += 1
                        sources = []
                    recall, extras = retention(refs, sources)
                    totals["source_quotes"] += len(sources)
                    if config["product"] != "2.10.0":
                        for source in sources:
                            note = mm.store.get_note_by_id(source["note_id"])
                            start, end = source["quote_start"], source["quote_end"]
                            if (
                                not note
                                or note.content.source_ref != source["source_ref"]
                                or not (0 <= start < end <= len(note.content.raw))
                                or note.content.raw[start:end] != source["quote"]
                            ):
                                raise ValueError("Source identity or quote interval mismatch")
                            totals["exact_quote_offsets"] += 1
                            totals["quotes_after_prefix"] += int(start >= 500)
                    totals["complete_body_in_quote"] += sum(
                        s["source_ref"] in corpus and corpus[s["source_ref"]] in s["quote"]
                        for s in sources
                    )
                    by_task[task].append(recall)
                    scores.append(recall)
                    totals["all_sources_retained"] += int(recall == 1.0)
                    totals["outside_set_sources"] += extras
                    totals["qa_rows"] += 1
            cluster_scores.append(mean(scores))
    return {
        "dataset": "CTIConnect multi-document synthesis",
        "license": "CC BY 4.0",
        "scope": "Conditional source retention under MemoryManager.synthesize(k=10) in a separate store per supplied context.",
        "revision": REVISION,
        "sha256": {BASE + path: digest for path, digest in FILES.items()},
        "config": config,
        "counts": dict(totals),
        "context_sets": len(groups),
        "corpus_reports": len(corpus),
        "distinct_referenced_reports": len({key for refs in groups for key in refs}),
        "source_recall_macro_by_set": mean(cluster_scores),
        "source_recall_macro_by_question": mean(s for values in by_task.values() for s in values),
        "tasks": {k: {"rows": len(v), "source_recall": mean(v)} for k, v in by_task.items()},
        "limitations": [
            "The supplied candidate lists have no distractors. This does not estimate open-corpus ranking.",
            "The mock generator isolates source selection. Textual entailment, answer quality and analyst utility are unmeasured.",
            "Complete-body context coverage is a queryless, single-report diagnostic. Quote checks use actual returned multi-source responses.",
            "Context sets can share reports. No fitting or random QA split is used.",
        ],
    }


def main():
    args = arguments(__doc__)
    inputs = {}
    for path, digest in FILES.items():
        file = fetch(args.data, Path(path).name, BASE + path, digest)
        inputs[file.stem] = [json.loads(line) for line in file.read_bytes().splitlines() if line]
    corpus, groups = collect(inputs.pop("preprocessed_reports"), inputs)
    save(args.output, "cticonnect", evaluate(corpus, groups))


if __name__ == "__main__":
    main()
