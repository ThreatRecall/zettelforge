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

from .common import BASELINE, CANDIDATE, product_digest, write_result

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
    if release not in {"2.10.0", CANDIDATE}:
        raise ValueError("Unsupported product version")
    return release


def verify_checkout():
    git = ["git", "-c", f"safe.directory={ROOT.as_posix()}", "-C", str(ROOT)]

    def check(*args):
        return subprocess.check_output([*git, *args], text=True).strip()  # noqa: S603

    if check("rev-parse", "v2.10.0^{commit}") != BASELINE:
        raise RuntimeError("Unexpected v2.10.0 tag")
    ref = BASELINE if product_version() == "2.10.0" else "HEAD"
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


def inventory(directory, tracks):
    release = product_version()
    fingerprint = product_digest()
    entries = {}
    failed = []
    for name in tracks:
        raw = (directory / (name + ".json")).read_bytes()
        result = json.loads(raw)
        status = result.get("status", "measured")
        if status == "measured":
            meta = result.get("config", result.get("runtime", {}))
            if meta.get("baseline") != BASELINE or meta.get("product") != release:
                raise ValueError(f"Missing release identity for {name}")
            if release == CANDIDATE and meta.get("source_sha256") != fingerprint:
                raise ValueError(f"Different product source for {name}")
            if release == CANDIDATE:
                failed.extend(candidate_failures(name, result))
        elif name == "pilot" and status == "partial":
            if not result.get("phases") or result.get("production_qualified") is not False:
                raise ValueError("Invalid partial pilot")
        elif status != "unverified" or name not in {"pilot", "rationale"}:
            raise ValueError(f"Unexpected status for {name}")
        if name == "invariants":
            failed.extend(result["failed_checks"])
            for method, row in result["matrix"].items():
                if row["misses"] or row["disclosures"] or row["unexpected"]:
                    failed.append(method)
        entries[name] = {"status": status, "sha256": hashlib.sha256(raw).hexdigest()}
    return {
        "release": release,
        "source_sha256": fingerprint,
        "baseline": BASELINE,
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
    if product_version() == CANDIDATE and output.is_relative_to(
        Path(__file__).parent.resolve() / "results"
    ):
        parser.error("Preserve the v2.10.0 baseline. Choose a new output directory.")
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
