"""Run Spec 004 in fresh processes and generate a conservative evidence inventory."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tomllib
from importlib.util import find_spec
from pathlib import Path

from .common import (
    BASELINE,
    BASELINES,
    COMMITS,
    SPEC007_CANDIDATES,
    archived,
    product_digest,
    verify_digest,
    verify_identity,
    write_result,
)

ROOT = Path(__file__).resolve().parents[2]
TRACKS = (
    "invariants",
    "cyber",
    "cyber_chunks",
    "cyber_probe",
    "guide",
    "azerg",
    "annoctr",
    "smah",
    "cticonnect",
    "eurepoc",
    "ccrb",
    "sql_probe",
    "trec",
    "cyber_repeat",
    "rationale",
    "pilot",
)
RESEARCH = {"smah", "eurepoc", "trec"}
VARIANTS = {
    "cyber_repeat": ("cyber", "cyber", []),
    "cyber_chunks": ("cyber", "cyber", ["--chunk-size", "1000"]),
    "cyber_probe": ("cyber", "cyber", ["--probe"]),
    "sql_probe": ("sql_probe", "ccrb", []),
}


def check_log(log):
    """A loaded model can still fail during recall. Fail closed for measured retrieval."""
    signals = (
        b"reranking_failed",
        b"vector_retrieval_failed",
        b"embedding_unavailable",
        b"recall_timed_out",
        b"fastembed_preload_failed",
        b"reranker_load_failed",
    )
    with log.open("rb") as lines:
        if any(any(marker in line for marker in signals) for line in lines):
            raise RuntimeError(f"Retrieval fallback detected in {log.name}")


def product_version():
    release = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"][
        "version"
    ]
    if release not in BASELINES:
        raise ValueError("Unsupported product version")
    return release


def verify_checkout():
    git = ["git", "-c", f"safe.directory={ROOT.as_posix()}", "-C", str(ROOT)]

    def check(*args):
        return subprocess.check_output([*git, *args], text=True).strip()  # noqa: S603

    if check("rev-parse", "v2.10.0^{commit}") != BASELINE:
        raise RuntimeError("Unexpected v2.10.0 tag")
    release = product_version()
    # The v2.11.0 and v2.12.0 releases were merged as source without tags.
    baseline = BASELINES[release]
    if check("rev-parse", baseline + "^{commit}") != baseline:
        raise RuntimeError(f"Unexpected source baseline for v{release}")
    ref = COMMITS.get(release, "HEAD")
    check(
        "diff", "--exit-code", "--quiet", ref, "--", "src", "config.default.yaml", "pyproject.toml"
    )
    if check("ls-files", "--others", "--exclude-standard", "--", "src") or any(
        (ROOT / name).exists() for name in ("config.yaml", "config.yml")
    ):
        raise RuntimeError("Use an unmodified release checkout without local configuration")
    spec = find_spec("zettelforge")
    if not spec or Path(spec.origin).resolve() != ROOT / "src" / "zettelforge" / "__init__.py":
        raise RuntimeError("Use an editable install from this checkout")


def candidate_failures(name, row):
    """Check Spec 005 safety and readback requirements independently of relevance."""
    if name == "invariants":
        diagnostics = row["citation_id_diagnostics"]
        if (
            diagnostics["self_reported_sources_with_forged_id"] != "unverified"
            or diagnostics["contradiction_claim_support"] != "unverified"
        ):
            yield "citation_scope"
        if not row["checks"] or not all(row["checks"].values()):
            yield "controlled_checks"
    if name == "azerg" and row["metrics"]["explicit_negative_pairs"]["asserted"]:
        yield "asserted_negative_pair"
    if name == "eurepoc":
        counts = row["counts"]
        if counts["future_claims_returned"] or counts["exact_cutoffs"] != counts["cutoffs"]:
            yield "temporal_claims"
        for backend in ("legacy", "sqlite"):
            if (
                counts[backend + "_reopened_exact_cutoffs"] != counts["cutoffs"]
                or counts[backend + "_reopened_unexpected"]
                or counts["legacy_final_matched" if backend == "legacy" else "final_matched"]
                != counts["unique_claims"]
            ):
                yield backend + "_claim_history"
    if name == "cticonnect":
        counts = row["counts"]
        if (
            counts["outside_set_sources"]
            or not counts["source_quotes"]
            or counts.get("exact_quote_offsets") != counts["source_quotes"]
        ):
            yield "source_intervals"
    if name == "sql_probe":
        for track, scores in row["metrics"].items():
            if (
                not scores["identical_order_and_scores"]
                == scores["rank"]["calls"]
                == scores["released"]["calls"]
            ):
                yield track + "_rank_equivalence"
    if name.startswith("cyber"):
        ingest = row["ingestion"]
        if ingest["stored_sources"] != ingest["source_count"] or ingest["failed_writes_by_type"]:
            yield name + "_readback"


def relationship_failures(row):
    """Count unreviewed candidates separately from any other typed edges."""
    ingest = row["ingestion"]
    if (
        not ingest["reports"]
        or ingest["reports"] != ingest["reports_with_any_notes"]
        or ingest["reports"] != ingest["stored_notes"]
        or ingest["blocked_report_writes"]
    ):
        yield "azerg_readback"
    metrics = row["metrics"]
    evidence = metrics.get("candidate_evidence")
    keys = ("total", "invalid", "judged", "matched", "unjudged")
    if not isinstance(evidence, dict) or any(
        type(evidence.get(k)) is not int or evidence[k] < 0 for k in keys
    ):
        yield "missing_candidate_evidence"
        return
    triples = metrics["mapped_directed_triples"]
    if (
        evidence["total"] != evidence["judged"] + evidence["unjudged"]
        or evidence["total"] > row["assertions"]
        or evidence["judged"] > triples["judged_predictions"]
        or evidence["matched"] > min(triples["matched"], evidence["judged"])
        or evidence["unjudged"] > metrics["other_or_unjudged_assertions"]
    ):
        yield "inconsistent_candidate_counts"
    if evidence["invalid"]:
        yield "invalid_candidate_evidence"
    if not evidence["matched"]:
        yield "no_directed_candidate_matches"


def failures(release, name, row):
    if release != "2.10.0":
        yield from candidate_failures(name, row)
    if release in SPEC007_CANDIDATES and name == "azerg":
        yield from relationship_failures(row)
    if name == "invariants":
        yield from row["failed_checks"]
        for method, counts in row["matrix"].items():
            if counts["misses"] or counts["disclosures"] or counts["unexpected"]:
                yield method


def inventory(directory, tracks):
    release = product_version()
    fingerprint = product_digest()
    verify_digest(release, fingerprint)
    entries = {}
    failed = []
    for name in tracks:
        raw = (directory / (name + ".json")).read_bytes()
        result = json.loads(raw)
        status = result.get("status", "measured")
        if status == "measured":
            verify_identity(name, result, release, fingerprint)
            failed.extend(failures(release, name, result))
        elif name == "pilot" and status == "partial":
            if not result.get("phases") or result.get("production_qualified") is not False:
                raise ValueError("Invalid partial pilot")
        elif status != "unverified" or name not in {"pilot", "rationale"}:
            raise ValueError(f"Unexpected status for {name}")
        entries[name] = {"status": status, "sha256": hashlib.sha256(raw).hexdigest()}
    return {
        "release": release,
        "source_sha256": fingerprint,
        "baseline": BASELINES[release],
        "results": entries,
        "failed_checks": sorted(set(failed)),
        "unverified": [k for k, v in entries.items() if v["status"] == "unverified"],
        "partial": [k for k, v in entries.items() if v["status"] == "partial"],
        "omitted": sorted(set(TRACKS) - set(tracks)),
        "production_qualified": False,
        "decision": "failed" if failed else "requires independent review and signed budgets",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tracks", nargs="+", choices=TRACKS, default=TRACKS)
    parser.add_argument("--noncommercial-research", action="store_true")
    parser.add_argument(
        "--inventory-only",
        action="store_true",
        help="Hash existing results without running benchmarks",
    )
    args = parser.parse_args()
    data = args.data.resolve()
    output = args.output.resolve()
    if archived(output):
        parser.error("Preserve the archived evidence. Choose a new output directory.")
    if data.is_relative_to(ROOT):
        parser.error("Keep the data directory outside the repository")
    if (
        not args.inventory_only
        and RESEARCH.intersection(args.tracks)
        and not args.noncommercial_research
    ):
        parser.error("Use --noncommercial-research for runs with restricted research data")
    verify_checkout()
    if not args.inventory_only:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ZETTELFORGE_", "AMEM_"))}
        env.update(PYTHONUTF8="1", OPENBLAS_NUM_THREADS="1")
        data.mkdir(parents=True, exist_ok=True)
        for name in args.tracks:
            module, folder, opts = VARIANTS.get(name, (name, name, []))
            cmd = [
                sys.executable,
                "-m",
                "benchmarks.qualification." + module,
                "--data",
                str(data / folder),
                "--output",
                str(output / (name + ".json")),
                *opts,
            ]
            sys.stderr.write(f"Running {name}\n")
            with (data / (name + ".log")).open("wb") as log:
                subprocess.run(cmd, env=env, cwd=ROOT, check=True, stdout=log, stderr=log)  # noqa: S603
            if name != "invariants":
                check_log(data / (name + ".log"))
    write_result(output / "inventory.json", inventory(output, args.tracks))


if __name__ == "__main__":
    main()
