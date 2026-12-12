"""Reproduce enterprise_names.json from the pinned local Enterprise ATT&CK STIX bundle.

Keep MITRE-ATTACK-LICENSE.txt alongside any distributed copy of the output.
This script never fetches input or imports the product or benchmark datasets.
"""

import argparse
import hashlib
import json
from pathlib import Path

VERSION = "20.1"
REVISION = "f59b03ecf828579d5f9e93683ce25b7e2e5fd9d7"
SOURCE = (
    f"https://raw.githubusercontent.com/mitre-attack/attack-stix-data/{REVISION}/"
    f"enterprise-attack/enterprise-attack-{VERSION}.json"
)
SHA256 = "539a843a7b53ed9749740b2123dddae3726b1a4831841c32aca740b011b910b5"


def project(objects: list[dict]) -> bytes:
    """Keep only active names, sorted aliases and technique ID/title pairs."""
    entities: list[list[str]] = []
    techniques: dict[str, str] = {}
    for obj in objects:
        if obj.get("revoked") or obj.get("x_mitre_deprecated"):
            continue
        kind = obj["type"]
        if kind == "attack-pattern":
            identifier = next(
                ref["external_id"]
                for ref in obj["external_references"]
                if ref.get("source_name") == "mitre-attack"
            )
            techniques[identifier] = obj["name"]
        elif kind in {"intrusion-set", "tool", "malware"}:
            aliases = set(obj.get("aliases", [])) | set(obj.get("x_mitre_aliases", []))
            aliases.discard(obj["name"])
            entities.append([kind, obj["name"], *sorted(aliases)])

    # One row per record keeps reviews readable. Write LF even on Windows.
    metadata = {
        "version": VERSION,
        "source": SOURCE,
        "sha256": SHA256,
        "license": "MITRE-ATTACK-LICENSE.txt",
    }
    lines = ["{"]
    lines.extend(f'  "{key}": {json.dumps(value)},' for key, value in metadata.items())
    lines.append('  "entities": [')
    lines.append(",\n".join("    " + json.dumps(row) for row in sorted(entities)))
    lines.extend(["  ],", '  "techniques": {'])
    lines.append(
        ",\n".join(
            f"    {json.dumps(key)}: {json.dumps(title)}"
            for key, title in sorted(techniques.items())
        )
    )
    lines.extend(["  }", "}", ""])
    return "\n".join(lines).encode("utf-8")


def build(source: Path, output: Path) -> None:
    """Verify the input before parsing and write only to a new file."""
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError(f"Expected Enterprise ATT&CK {VERSION} bundle with SHA-256 {SHA256}")
    result = project(json.loads(raw)["objects"])
    with output.open("xb") as stream:
        stream.write(result)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help=f"Local copy of {SOURCE}")
    parser.add_argument("output", type=Path, help="Path for a new JSON file")
    args = parser.parse_args()
    try:
        build(args.source, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
