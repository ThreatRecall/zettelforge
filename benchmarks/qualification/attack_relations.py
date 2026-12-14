"""Supplemental group-to-software relation recall on Enterprise ATT&CK descriptions."""

import argparse
import json
import logging
import os
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from unittest.mock import patch

from scripts.build_cti_vocabulary import SHA256, SOURCE, VERSION

from ._graph import normalize, ratio
from .common import PREVIOUS, SPEC007_CANDIDATES, fetch, write_result
from .decisions import identity

FAMILIES = {"intrusion-set": "group", "tool": "software", "malware": "software"}


def prose(text):
    """Keep displayed link labels, never infer names from URLs or STIX references."""
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text)
    return re.sub(r"\(Citation:[^)]*\)", "", text).strip()


def prepare(objects):
    active = {}
    names = defaultdict(set)
    for obj in objects:
        if obj.get("revoked") or obj.get("x_mitre_deprecated"):
            continue
        if obj["id"] in active:
            raise ValueError("Ambiguous active STIX ID")
        active[obj["id"]] = obj
        family = FAMILIES.get(obj["type"])
        if family:
            for name in (obj["name"], *obj.get("aliases", []), *obj.get("x_mitre_aliases", [])):
                names[family, normalize(name)].add(obj["id"])
    # No product aliases are used to construct or disambiguate the reference labels.
    unique = {k: next(iter(v)) for k, v in names.items() if len(v) == 1}
    gold = defaultdict(set)
    counts = Counter(active_uses=0, missing=0, citation_only=0, non_english=0)
    for rel in active.values():
        if rel["type"] != "relationship" or rel["relationship_type"] != "uses":
            continue
        source, target = rel["source_ref"], rel["target_ref"]
        if active.get(source, {}).get("type") != "intrusion-set" or active.get(target, {}).get(
            "type"
        ) not in {"tool", "malware"}:
            continue
        counts["active_uses"] += 1
        if rel.get("lang", "en").lower().split("-")[0] != "en":
            counts["non_english"] += 1
            continue
        raw = rel.get("description", "").strip()
        if not raw:
            counts["missing"] += 1
            continue
        text = prose(raw)
        if not text:
            counts["citation_only"] += 1
            continue
        if "](http" in text or "(Citation:" in text:
            raise ValueError("Unparsed ATT&CK markup")
        gold[text].add((source, "USES", target))
    if not gold:
        raise ValueError("No group-to-software descriptions")
    counts["descriptions"] = len(gold)
    counts["gold"] = sum(map(len, gold.values()))
    return active, unique, gold, dict(counts)


def extractor(version, root):
    """Direct component paths used by ingestion, without index writes or remote resolution."""
    from zettelforge.alias_resolver import AliasResolver
    from zettelforge.entity_indexer import explicit_relations

    resolver = AliasResolver(alias_file=root / "unused.json")
    resolver._typedb_available = False
    if version in SPEC007_CANDIDATES:
        from zettelforge.relationship_extractor import extract_relationships

    def predict(text):
        for _, subject, _, target, predicate, *_ in explicit_relations(text, resolver):
            yield subject, predicate, target, "asserted"
        if version in SPEC007_CANDIDATES:
            for item in extract_relationships(text):
                subject = resolver.resolve_for_index(item.from_type, item.from_value)
                target = resolver.resolve_for_index(item.to_type, item.to_value)
                if subject != target:
                    yield subject, item.relationship, target, "candidate"

    return predict


def evaluate(objects, predict):
    active, unique, gold, counts = prepare(objects)
    matched = Counter(asserted=0, candidate=0)
    titles = predicted = 0
    for text, expected in gold.items():
        proposals = {}
        literal = set()
        for subject, predicate, target, origin in predict(text):
            if predicate != "USES":
                continue
            a, b = normalize(subject), normalize(target)
            # Preserve an unmatched surface as a distinct unjudged prediction.
            key = (
                unique.get(("group", a), ("unknown", a)),
                predicate,
                unique.get(("software", b), ("unknown", b)),
            )
            if key not in proposals or origin == "asserted":
                proposals[key] = origin
            if key in expected and (
                a == normalize(active[key[0]]["name"]) and b == normalize(active[key[2]]["name"])
            ):
                literal.add(key)
        titles += len(literal)
        predicted += len(proposals)
        matched.update(proposals[k] for k in expected & proposals.keys())
    return {
        "counts": counts,
        "metrics": {
            "uses_predictions": predicted,
            "matched": matched.total(),
            "matched_by_origin": dict(matched),
            "matched_without_alias_expansion": titles,
            "other_or_unjudged_uses": predicted - matched.total(),
            "recall": ratio(matched.total(), counts["gold"]),
        },
    }


def measure(data, expected):
    if expected not in (PREVIOUS, *SPEC007_CANDIDATES):
        raise ValueError("Expected a Spec 007 product")
    source = fetch(data, SOURCE.rsplit("/", 1)[-1], SOURCE, SHA256)
    with (
        tempfile.TemporaryDirectory(prefix="zf007-attack-") as tmp,
        patch.dict(
            os.environ,
            AMEM_DATA_DIR=tmp,
            ZETTELFORGE_TELEMETRY_DIR=str(Path(tmp) / "logs"),
            ZETTELFORGE_EMBEDDING_PROVIDER="mock",
            ZETTELFORGE_LLM_PROVIDER="mock",
            ZETTELFORGE_ENRICHMENT_ENABLED="false",
        ),
    ):
        try:
            meta = identity(expected)
            metrics = evaluate(
                json.loads(source.read_bytes())["objects"], extractor(expected, Path(tmp))
            )
        finally:
            logging.shutdown()
    return {
        "runtime": meta,
        "source": SOURCE,
        "sha256": SHA256,
        "dataset_version": VERSION,
        "license": "src/zettelforge/data/MITRE-ATTACK-LICENSE.txt",
        "scope": "Active Enterprise ATT&CK group-to-software uses relationships with English or default-language prose. Extract from visible descriptions only, excluding citation markup and link URLs. No storage, models or retrieval.",
        "scoring": "Distinct ordered subject, USES and object per cleaned description. Resolve only unambiguous active STIX names or aliases within each endpoint family after case folding and collapsing spaces and hyphens. Source assertions take priority over duplicate suggestions. Endpoint type accuracy is unscored.",
        "limitations": [
            "The product shares ATT&CK names and aliases. Descriptions or source reporting may overlap development data. This diagnostic cannot establish independent out-of-domain generalization.",
            "Only positive reference triples are available. Additional predictions are unjudged. Precision and false positive rates cannot be estimated.",
        ],
        "production_qualified": False,
        **metrics,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-version", choices=(PREVIOUS, *SPEC007_CANDIDATES), required=True)
    args = parser.parse_args()
    if args.data.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("Keep the data directory outside the repository")
    write_result(args.output, measure(args.data, args.expect_version))


if __name__ == "__main__":
    main()
