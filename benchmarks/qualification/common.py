"""Version guard, input integrity and source-level metrics."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import platform
import sqlite3
import statistics
import sys
import tempfile
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from urllib.request import urlopen

BASELINE = "cce4044c401f87b063c0c51462ce54c51c8e9ac5"
PREVIOUS = "2.12.0"
PREVIOUS_COMMIT = "e289768d254b4de31c653a3231fe4f5bdcfd9628"
PREVIOUS_SHA256 = "591861cd251e831dc1a0fa934a21e3e3301d76f703ad9dda7d0c16d9c0a6e61c"
CANDIDATE = "2.13.1"
SPEC007_CANDIDATES = ("2.13.0", CANDIDATE)
COMMITS = {
    "2.10.0": BASELINE,
    "2.11.0": "826ff366694351e7e64e74659ba2f5bbbed1dc78",
    PREVIOUS: PREVIOUS_COMMIT,
}
SOURCE_DIGESTS = {
    "2.11.0": "e021215e3e077608b332e357347153a46ffcdea8a157afc4f5a4a30183fcda7b",
    PREVIOUS: PREVIOUS_SHA256,
}
# Each receipt names the baseline in force when it was measured.
BASELINES = {
    "2.10.0": BASELINE,
    "2.11.0": BASELINE,
    PREVIOUS: COMMITS["2.11.0"],
    **dict.fromkeys(SPEC007_CANDIDATES, PREVIOUS_COMMIT),
}


def verify_digest(release, fingerprint):
    if release in SOURCE_DIGESTS and fingerprint != SOURCE_DIGESTS[release]:
        raise ValueError(f"Unpinned v{release} source digest")


def verify_identity(name, row, release, fingerprint):
    """Bind each measurement to exactly one release and source revision."""
    meta = row.get("runtime", row.get("config", {}))
    if (
        ("runtime" in row and "config" in row)
        or row.get("version", release) != release
        or meta.get("baseline") != BASELINES[release]
        or meta.get("product") != release
    ):
        raise ValueError(f"Missing or inconsistent release identity for {name}")
    if release != "2.10.0" and meta.get("source_sha256") != fingerprint:
        raise ValueError(f"Different product source for {name}")


def product_digest(root: Path | None = None):
    """Identify the measured source tree independent of Git line-ending conversions."""
    if root is None:
        root = Path(__file__).resolve().parents[2]
    files = [root / "config.default.yaml", root / "pyproject.toml"]
    files.extend(
        p
        for p in (root / "src" / "zettelforge").rglob("*")
        if p.is_file() and p.suffix in {".py", ".txt", ".json", ".yaml", ".yml"}
    )
    digest = hashlib.sha256()
    for p in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
        digest.update(p.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).digest())
    return digest.hexdigest()


def fetch(directory, name, url, expected):
    if not url.startswith("https://"):
        raise ValueError("Expected an HTTPS benchmark artifact")
    path = Path(directory) / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(url, timeout=90) as response:  # noqa: S310 - fixed HTTPS URLs and pinned digests
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Unexpected download for {name}")
        path.write_bytes(data)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Hash mismatch for {name}")
    return path


def archived(path):
    """Guard both complete runs and direct per-track/probe writes."""
    root = Path(__file__).resolve().parent
    target = Path(path).resolve()
    return any(
        target.is_relative_to(root / folder)
        for folder in ("results", "results-2.11", "results-2.12", "results-2.13")
    )


def write_result(path, result):
    path = Path(path)
    if archived(path):
        raise ValueError("Keep generated results outside the archived evidence directories")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


@contextmanager
def runtime():
    # Each CLI is a fresh process. Do not inherit a live database or remote provider.
    with tempfile.TemporaryDirectory(prefix="zf004-") as root:
        os.environ.update(
            AMEM_DATA_DIR=root,
            ZETTELFORGE_TELEMETRY_DIR=str(Path(root) / "telemetry"),
            ZETTELFORGE_TELEMETRY_DEBUG="false",
            ZETTELFORGE_BACKEND="sqlite",
            ZETTELFORGE_LLM_PROVIDER="mock",
            ZETTELFORGE_ENRICHMENT_ENABLED="false",
            ZETTELFORGE_EMBEDDING_PROVIDER="fastembed",
            AMEM_EMBEDDING_MODEL="nomic-ai/nomic-embed-text-v1.5-Q",
            ZETTELFORGE_RERANK_ENABLED="true",
        )
        from zettelforge import __file__ as package_file
        from zettelforge import __version__
        from zettelforge.config import get_config

        if __version__ not in BASELINES:
            raise RuntimeError("Unexpected product version")
        fingerprint = product_digest(Path(package_file).resolve().parents[2])
        verify_digest(__version__, fingerprint)
        cfg = get_config()
        cfg.llm.fallback = ""
        cfg.enrichment.enabled = False
        cfg.llm_ner.enabled = False
        meta = {
            "product": __version__,
            "source_sha256": fingerprint,
            "baseline": BASELINES[__version__],
            "platform": platform.system(),
            "processor": platform.processor(),
            "logical_cpus": os.cpu_count(),
            "python": sys.version.split()[0],
            "sqlite": sqlite3.sqlite_version,
            "fastembed": version("fastembed"),
            "lancedb": version("lancedb"),
            "embedding": cfg.embedding.model,
            "embedding_threads": cfg.embedding.threads,
            "reranker": cfg.retrieval.rerank_model,
            "rerank_threads": cfg.retrieval.rerank_threads,
            "enrichment": False,
            "generative_llm": False,
        }
        try:
            yield Path(root), meta
        finally:
            # The released audit handler holds the file open on Windows.
            logging.shutdown()


def ranking(ids, positives):
    """Macro inputs for known positives. Unjudged items are not confirmed negatives."""
    if not positives:
        raise ValueError("Use a separate abstention test for unanswerable queries")
    hits = [i for i, x in enumerate(dict.fromkeys(ids), 1) if i <= 10 and x in positives]
    return {
        "recall5": sum(i <= 5 for i in hits) / len(positives),
        "recall10": len(hits) / len(positives),
        "hit1": float(1 in hits),
        "hit10": float(bool(hits)),
        "mrr10": 1 / hits[0] if hits else 0.0,
    }


def ndcg10(ids, grades, *, exponential=False):
    """Use linear gain for NIST and exponential for CCRB."""

    def dcg(vals):
        return sum(
            (2**x - 1 if exponential else x) / math.log2(i + 2) for i, x in enumerate(vals[:10])
        )

    ideal = dcg(sorted(grades.values(), reverse=True))
    if ideal <= 0:
        raise ValueError("No graded positives")
    return dcg([grades.get(i, 0) for i in dict.fromkeys(ids)]) / ideal


def avg(rows):
    if not rows:
        return {}
    return {k: round(statistics.fmean(r[k] for r in rows), 6) for k in rows[0]}


def timing(ms):
    if not ms:
        raise ValueError("No timings")
    return {
        "calls": len(ms),
        "p50_ms": round(statistics.median(ms), 3),
        "p95_ms": round(sorted(ms)[math.ceil(0.95 * len(ms)) - 1], 3),
    }


def compare(left, right, key):
    if len(left) != len(right) or not left:
        raise ValueError("Expected paired observations")
    differences = [b[key] - a[key] for a, b in zip(left, right, strict=True)]
    return {
        "improved": sum(x > 0 for x in differences),
        "worse": sum(x < 0 for x in differences),
        "tied": sum(x == 0 for x in differences),
        "delta": round(statistics.fmean(differences), 6),
    }
