"""Evaluate time-scoped assertion retention on EuRepoC v1.3 (noncommercial research)."""

import csv
import hashlib
from collections import Counter, defaultdict
from datetime import date, timedelta

from .common import fetch
from .cticonnect import arguments, isolated, manager, save

URL = "https://zenodo.org/records/14965395/files/eurepoc_attribution_dataset_1.3.csv?download=1"
DIGEST = "a39030626d7b2187dc7831d765f16a42391406038c0939b0d529d4ca44e32b23"


def opaque(*fields):
    return hashlib.sha256("\0".join(fields).encode()).hexdigest()


def named(value):
    return value.strip().casefold() not in {"", "unknown", "not available"}


def claims(rows):
    """Project source rows to unique dated claims without inferring missing dates."""
    groups = defaultdict(set)
    counts = Counter()
    for row in rows:
        counts["raw_rows"] += 1
        if not row["incident_id"] or not row["attribution_id"]:
            raise ValueError("Missing incident or attribution ID")
        try:
            when = date(*(int(row["attribution_" + x]) for x in ("year", "month", "day")))
        except ValueError:
            counts["excluded_missing_or_invalid_day"] += 1
            continue
        if not named(row["initiator_name"]):
            counts["excluded_unnamed_initiator"] += 1
            continue
        actor, company = row["attributing_actor"], row["attributing_company"]
        if not (named(actor) or named(company)):
            counts["excluded_unnamed_claimant"] += 1
            continue
        claimant = opaque(actor, company, row["attributing_country"])
        source = opaque(row["attribution_id"], claimant)
        case = opaque(row["incident_id"])
        claim = (when, opaque(row["initiator_name"]), claimant, source)
        counts["repeated_projections"] += int(claim in groups[case])
        groups[case].add(claim)
    counts["incidents"] = len(groups)
    counts["unique_claims"] = sum(map(len, groups.values()))
    return groups, counts


def stamp(day):
    return day.isoformat() + "T00:00:00Z"


def cutoffs(group):
    days = sorted({day for day, *_ in group})
    for cutoff in [days[0] - timedelta(days=1), *days]:
        yield stamp(cutoff), {(stamp(day), *rest) for day, *rest in group if day <= cutoff}


def observe(mm, case, cutoff):
    edges = mm.get_entity_relationships("incident", case, at_time=cutoff)
    return observations(edges)


def observations(edges):
    return {
        (
            edge["edge_properties"].get("valid_from"),
            edge["node"]["entity_value"],
            edge["edge_properties"].get("attributed_by"),
            edge.get("note_id"),
        )
        for edge in edges
        if edge["relationship"] == "ATTRIBUTED_TO" and edge["edge_type"] == "asserted"
    }


def legacy_claims(kg, case):
    node = kg.get_node("incident", case)
    if not node:
        return set()
    found = set()
    for edge in kg.get_outgoing_edges(node["node_id"]):
        props = edge["properties"]
        node = kg.get_node_by_id(edge["to_node_id"])
        if edge["relationship"] == "ATTRIBUTED_TO" and edge["edge_type"] == "asserted":
            found.add(
                (
                    props.get("valid_from"),
                    node["entity_value"],
                    props.get("attributed_by"),
                    props.get("note_id"),
                )
            )
    return found


def evaluate(groups, counts):
    with isolated() as (root, config), manager(root / "claims") as mm:
        from zettelforge.knowledge_graph import get_knowledge_graph

        for case, group in groups.items():
            for day, actor, claimant, source in sorted(group):
                mm.ingest_relationship(
                    "incident",
                    case,
                    "actor",
                    actor,
                    "ATTRIBUTED_TO",
                    {"valid_from": stamp(day), "note_id": source, "attributed_by": claimant},
                )
        kg = get_knowledge_graph()
        for case, group in groups.items():
            complete = {(stamp(day), *rest) for day, *rest in group}
            counts["multiple_claim_dates"] += int(len({c[0] for c in complete}) > 1)
            multi = len({c[1] for c in complete}) > 1
            counts["multiple_named_initiators"] += int(multi)
            for cutoff, expected in cutoffs(group):
                found = observe(mm, case, cutoff)
                counts["cutoffs"] += 1
                counts["exact_cutoffs"] += int(found == expected)
                counts["expected_claim_cutoff_pairs"] += len(expected)
                counts["returned_claim_cutoff_pairs"] += len(found)
                counts["correct_claim_cutoff_pairs"] += len(found & expected)
                counts["future_claims_returned"] += len(found & (complete - expected))
            # Final cutoff includes every known claim.
            counts["final_matched"] += len(found & complete)
            counts["multiple_initiators_all_retained"] += int(multi and complete == found)
            counts["legacy_final_matched"] += len(legacy_claims(kg, case) & complete)
        if config["product"] != "2.10.0":
            from zettelforge.knowledge_graph import KnowledgeGraph

            mm.flush()
            mm.store.close()
            mm.store.initialize()
            reopened = KnowledgeGraph(str(kg.nodes_file.parent))
            for case, group in groups.items():
                for cutoff, expected in cutoffs(group):
                    sqlite = observe(mm, case, cutoff)
                    historical = observations(
                        reopened.get_neighbors("incident", case, at_time=cutoff)
                    )
                    for backend, actual in (("sqlite", sqlite), ("legacy", historical)):
                        counts[f"{backend}_reopened_exact_cutoffs"] += int(actual == expected)
                        counts[f"{backend}_reopened_unexpected"] += len(actual - expected)
    correct = counts["correct_claim_cutoff_pairs"]
    return {
        "dataset": "EuRepoC attribution v1.3",
        "sha256": {URL: DIGEST},
        "license": "CC BY-NC 4.0, noncommercial research",
        "scope": "Structured graph replay via ingest_relationship and get_entity_relationships at each claim day and one day before the first.",
        "config": config,
        "counts": dict(counts),
        "as_of_recall": correct / counts["expected_claim_cutoff_pairs"],
        "as_of_precision": correct / counts["returned_claim_cutoff_pairs"]
        if counts["returned_claim_cutoff_pairs"]
        else None,
        "limitations": [
            "The input supplies assertions. This tests retention, provenance and temporal filtering, not extraction, resolution or attribution accuracy.",
            "Incident, named initiator and claimant (actor, company, country) are opaque keys. Source is keyed by attribution ID and claimant.",
            "Valid from midnight UTC on attribution day with no inferred retraction. Multiple names can reflect joint activity or competing claims.",
            "Each cutoff weights each known claim once. The legacy count inspects the live JSONL compatibility graph separately from SQLite.",
        ],
    }


def main():
    args = arguments(__doc__)
    path = fetch(args.data, "claims.csv", URL, DIGEST)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        groups, counts = claims(csv.DictReader(handle))
    save(args.output, "eurepoc", evaluate(groups, counts))


if __name__ == "__main__":
    main()
