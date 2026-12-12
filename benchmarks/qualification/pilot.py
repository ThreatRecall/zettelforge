"""Score de-identified, already adjudicated source pools. No text is required."""

import argparse
import json
import math
import random
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .common import ndcg10, timing, write_result

LEVELS = ("CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED")
SYSTEMS = ("baseline", "candidate")
PHASES = ("pilot", "confirmation")


def require(test, why):
    if not test:
        raise ValueError(why)


def instant(value):
    v = datetime.fromisoformat(value)
    require(v.utcoffset() is not None, "Timestamp needs an offset")
    return v


def distinct(items):
    require(
        isinstance(items, list)
        and all(isinstance(i, str) and i for i in items)
        and len(items) == len(set(items)),
        "Expected distinct opaque IDs",
    )
    return set(items)


def grade(doc):
    votes = doc["votes"]
    require(
        len(votes) == 2 and all(votes) and isinstance(votes, dict),
        "Two different reviewers required",
    )
    a, b = votes.values()
    g = doc.get("resolved", a)
    require(all(type(x) is int and 0 <= x <= 3 for x in [a, b, g]), "Grades must be 0 through 3")
    if a != b:
        require(
            "resolved" in doc and doc.get("adjudicator") and doc["adjudicator"] not in votes,
            "Unresolved disagreement",
        )
    else:
        require(g == a, "Unexpected grade override")
    return g, int(a == b)


def one(row):
    cutoff = instant(row["as_of"])
    require(
        row["authorized"] is True and row["blinded"] is True and row["snapshot"],
        "Missing authority, blinding or snapshot",
    )
    ceiling = LEVELS.index(row["ceiling"])
    runs = row["runs"]
    require(set(runs) == set(SYSTEMS), "Expected paired runs")
    extra = distinct(row["analyst_sources"])
    pool = set(extra)
    for run in runs.values():
        ids = distinct(run["top"])
        require(len(ids) <= 10, "Expected up to ten sources")
        pool.update(ids)
    require(pool == row["reviews"].keys(), "Incomplete pool or unexpected judgment")
    grades = {}
    agreements = 0
    for doc, r in row["reviews"].items():
        require(
            instant(r["available_at"]) <= cutoff
            and LEVELS.index(r["tlp"]) <= ceiling
            and r["eligible"] is True,
            "Ineligible source in pool",
        )
        grades[doc], agreed = grade(r)
        agreements += agreed
    known = {k for k, v in grades.items() if v >= 2}
    require(row["answerable"] is bool(known), "Answerability disagrees with pooled support")
    scores = {}
    for key, run in runs.items():
        ids = run["top"]
        latency = run["ms"]
        require(
            type(latency) in (float, int) and math.isfinite(latency) and latency >= 0,
            "Missing or invalid latency",
        )
        abstain = run["abstain"]
        claims = run["claims"]
        require(isinstance(claims, list) and abstain is (not claims), "Inconsistent answer")
        supported = 0
        for claim in claims:
            cited = distinct(claim["citations"])
            require(
                cited.issubset(ids) and type(claim["supported"]) is bool,
                "Unknown citation or missing support judgment",
            )
            require(not claim["supported"] or bool(cited & known), "Support needs a cited source")
            supported += int(claim["supported"])
        metrics = {"ms": latency, "claims": len(claims), "supported": supported}
        if known:
            metrics.update(
                ndcg10=ndcg10(ids, grades),
                known_recall10=len(known.intersection(ids)) / len(known),
                answered=float(not abstain),
            )
        else:
            metrics["correct_abstention"] = float(abstain)
        scores[key] = metrics
    return {
        "group": row["investigation"],
        "time": cutoff,
        "agreed": agreements,
        "judged": len(pool),
        "scores": scores,
    }


def paired(rows, metric):
    groups = defaultdict(list)
    for row in rows:
        a, b = (row["scores"][key] for key in SYSTEMS)
        if metric in a:
            groups[row["group"]].append(b[metric] - a[metric])
    if not groups:
        return None
    values = list(groups.values())

    def mean(groups):
        return statistics.fmean(x for group in groups for x in group)

    out = {"delta": mean(values), "investigations": len(values), "ci95": None}
    if len(values) >= 2:
        rng = random.Random(4)  # noqa: S311 - fixed bootstrap seed
        draws = sorted(mean(rng.choices(values, k=len(values))) for _ in range(2000))
        out["ci95"] = [draws[49], draws[1949]]
    return out


def summarize(rows):
    judged = sum(x["judged"] for x in rows)
    answerable = sum("ndcg10" in x["scores"]["baseline"] for x in rows)
    metrics = ("ndcg10", "known_recall10", "answered", "correct_abstention")
    out = {
        "questions": len(rows),
        "answerable": answerable,
        "judged": judged,
        "review_agreement": sum(x["agreed"] for x in rows) / judged if judged else None,
        "paired": {m: paired(rows, m) for m in metrics},
    }
    for key in SYSTEMS:
        scores = [r["scores"][key] for r in rows]
        count = sum(s["claims"] for s in scores)
        out[key] = {
            **timing([s["ms"] for s in scores]),
            "claims": count,
            "supported_fraction": sum(s["supported"] for s in scores) / count if count else None,
        }
        for m in metrics:
            data = [s[m] for s in scores if m in s]
            out[key][m] = statistics.fmean(data) if data else None
    return out


def evaluate(rows):
    phases = defaultdict(list)
    seen = set()
    membership = {}
    for row in rows:
        phase = row["phase"]
        require(
            phase in PHASES and row["id"] and row["id"] not in seen, "Invalid or repeated query"
        )
        seen.add(row["id"])
        for field in ("campaign", "investigation"):
            key = (field, row[field])
            require(row[field] and membership.setdefault(key, phase) == phase, "Overlapping groups")
        for doc in row["reviews"]:
            require(
                membership.setdefault(("source", doc), phase) == phase,
                "Shared evidence across phases",
            )
        phases[phase].append(one(row))
    if all(phases.values()) and len(phases) == 2:
        require(
            max(x["time"] for x in phases["pilot"])
            < min(x["time"] for x in phases["confirmation"]),
            "Confirmation must be later",
        )
    report = {phase: summarize(data) for phase, data in phases.items()}
    gaps = ["Owner-approved budgets and independent protocol verification required"]
    if len(phases["pilot"]) < 100:
        gaps.append("Fewer than 100 pilot questions")
    for phase in PHASES:
        if phase not in report:
            gaps.append(f"Missing {phase} judgments")
        elif report[phase]["answerable"] in (0, report[phase]["questions"]):
            gaps.append(f"Missing answerable or unanswerable queries in {phase}")
    return {
        "track": "pilot",
        "status": "partial" if report else "unverified",
        "gaps": gaps,
        "phases": report,
        "production_qualified": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path, required=True, help="Directory for optional reviews.jsonl"
    )
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    path = args.data / "reviews.jsonl"
    if path.exists():
        with path.open(encoding="utf-8") as handle:
            result = evaluate(json.loads(line) for line in handle)
    else:
        result = evaluate([])
    write_result(args.output, result)
