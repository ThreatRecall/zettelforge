# /// script
# requires-python = ">=3.11"
# dependencies = ["zettelforge==2.13.1"]
# ///
"""Review a past hunt with a newer Sigma rule using a disposable decision journal.

From the checkout, run: uv run --no-project examples/review_hunt.py
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
from typing import TextIO
from urllib.error import URLError
from urllib.request import urlopen

from zettelforge import Decision, DecisionMemory, Fact, SourceStatus, __version__
from zettelforge.sigma.entities import from_rule_dict
from zettelforge.sigma.parser import parse_yaml

if __package__:
    from .athf_bridge import parse_hunt
else:
    from athf_bridge import parse_hunt

HUNT = (
    "Nebulock-Inc/agentic-threat-hunting-framework/"
    "7fd72a1b2a7378bee4a0e3b2bf8272b8abc1b9da/hunts/production/2025/Q2/H-0004.md",
    "5ace1a2c83725dc4bf535861ac91d61a179fcb6dd830b80beb9a430981e4bb78",
)
RULE = (
    "SigmaHQ/sigma/f4a212d3de9f708b25982eac20488578be00dc20/"
    "rules-emerging-threats/2026/Malware/Axios-NPM-Compromise/"
    "file_event_win_axios_npm_compromise_indicators.yml",
    "d46f6a3600c66b69468d8bfba63b54653800a80fb4eef44e3b890ea7ee6cc9b0",
)
CASE = "training-04"
RATIONALE = "Review file-event coverage. Keep the earlier negative finding intact."
PROTOCOL = "2024-11-05"
TOOLS = {
    "zettelforge_decision_replay",
    "zettelforge_decision_history",
    "zettelforge_decision_traverse",
    "zettelforge_decision_precedents",
}


def download(path: str, digest: str) -> str:
    """Read only the two public inputs pinned above. Check bytes before parsing."""
    try:
        with urlopen("https://raw.githubusercontent.com/" + path, timeout=20) as response:
            data = response.read(65537)
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(
            f"Cannot fetch {path}. Check access to raw.githubusercontent.com."
        ) from exc
    if len(data) > 65536 or hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError(f"Unexpected bytes for {path}. Stopping before parsing.")
    return data.decode("utf-8")


def record_review(root: Path, hunt: str, rule: str) -> dict[str, str]:
    """Compare technique IDs and record two reviewed tags in a new exercise today."""
    path = root / "hunt.md"
    path.write_text(hunt, encoding="utf-8")
    parsed = parse_hunt(path)
    if not parsed or not all(parsed["sections"].values()):
        raise ValueError("Expected all four ATHF hunt sections.")
    metadata = parsed["frontmatter"]
    sigma, edges = from_rule_dict(parse_yaml(rule))
    if metadata["output_type"] != "negative_finding" or not sigma.date:
        raise ValueError("Expected a negative hunt and a dated rule.")
    if date.fromisoformat(str(metadata["completed_date"])) >= date.fromisoformat(sigma.date):
        raise ValueError("The example requires a rule dated after the hunt.")

    # A shared tag is a reason to compare coverage. It cannot establish a shared incident.
    tags = {e["to_value"].upper() for e in edges if e["to_type"] == "AttackPattern"}
    shared = tags.intersection(t.upper() for t in metadata["techniques"])
    if shared != {"T1195.002"}:
        raise ValueError("Expected the two sources to share T1195.002.")
    technique = shared.pop()
    sys.stdout.write(
        f"{metadata['hunt_id']} ended {metadata['completed_date']} with a negative finding.\n"
        f"Sigma {sigma.rule_id} dated {sigma.date} is {sigma.rule_status}.\n"
        f"Shared ATT&CK technique: {technique}\n"
    )

    journal = DecisionMemory(root, tenant_id="training")
    quotes = {}
    for source, identifier, text, quote in (
        ("athf", metadata["hunt_id"], hunt, technique),
        ("sigma", sigma.rule_id, rule, "attack." + technique.lower()),
    ):
        now = datetime.now(UTC)
        journal.reconcile(
            SourceStatus(
                source_id=source,
                domain="review",
                owner="training reviewer",
                tlp="CLEAR",
                reconciled_at=now,
                refresh_seconds=3600,
            )
        )
        offset = text.index(quote)
        revision = source + "-1"
        journal.record_fact(
            Fact(
                fact_id=source,
                revision_id=revision,
                source_id=source,
                domain="review",
                reviewer="training reviewer",
                tlp="CLEAR",
                subject_type=source,
                subject=identifier,
                predicate="TAGGED_WITH",
                object_type="technique",
                object_value=technique,
                valid_from=now,
                quote_start=offset,
                quote_end=offset + len(quote),
            ),
            source_text=text,
        )
        quotes[revision] = quote
    journal.record_decision(
        Decision(
            case_id=CASE,
            revision_id="review-1",
            domain="review",
            disposition="review-coverage",
            analyst="training reviewer",
            decided_at=datetime.now(UTC),
            policy_revision="training-v1",
            rationale=RATIONALE,
            tlp="CLEAR",
            evidence=tuple(quotes),
        )
    )
    return quotes


def request_replay(writer: TextIO, reader: TextIO) -> dict | None:
    """Verify the running server and complete tool inventory before sending the case ID."""

    def request(number: int, method: str, params: dict) -> dict:
        msg = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
        writer.write(json.dumps(msg) + "\n")
        writer.flush()
        line = reader.readline(65536)
        if not line.endswith("\n"):
            raise RuntimeError(f"No complete MCP reply to {method}.")
        reply = json.loads(line)
        if (
            reply.get("jsonrpc") != "2.0"
            or reply.get("id") != number
            or "error" in reply
            or not isinstance(reply.get("result"), dict)
        ):
            raise RuntimeError(f"Invalid MCP reply to {method}.")
        return reply["result"]

    hello = request(
        1,
        "initialize",
        {
            "protocolVersion": PROTOCOL,
            "capabilities": {},
            "clientInfo": {"name": "hunt-review", "version": "1"},
        },
    )
    if hello.get("protocolVersion") != PROTOCOL or hello.get("serverInfo") != {
        "name": "zettelforge",
        "version": __version__,
    }:
        raise RuntimeError("Unexpected MCP server or version.")
    writer.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    inventory = request(2, "tools/list", {})
    names = [tool["name"] for tool in inventory["tools"]]
    if len(names) != len(TOOLS) or set(names) != TOOLS or inventory.get("nextCursor"):
        raise RuntimeError("Expected exactly four decision tools.")
    result = request(
        3,
        "tools/call",
        {
            "name": "zettelforge_decision_replay",
            "arguments": {"case_id": CASE},
        },
    )
    if result.get("isError"):
        raise RuntimeError("The decision reader rejected the replay.")
    return json.loads(result["content"][0]["text"])["replay"]


def replay(root: Path, sources: list[str]) -> dict | None:
    """Start a dedicated process for each source allowlist."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ZETTELFORGE_", "AMEM_"))}
    env.update(
        ZETTELFORGE_MCP_DECISION_ROOT=str(root),
        ZETTELFORGE_MCP_DECISION_TENANT_ID="training",
        ZETTELFORGE_MCP_DECISION_DOMAIN="review",
        ZETTELFORGE_MCP_DECISION_MAX_TLP="CLEAR",
        ZETTELFORGE_MCP_DECISION_SOURCE_IDS=json.dumps(sources),
        ZETTELFORGE_DATA_DIR=str(root),
        AMEM_DATA_DIR=str(root),
        HF_HUB_OFFLINE="1",
    )
    with subprocess.Popen(
        [sys.executable, "-I", "-m", "zettelforge.mcp"],
        cwd=root,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    ) as server:
        timeout = Timer(60, server.kill)
        timeout.start()
        try:
            if server.stdin is None or server.stdout is None:
                raise RuntimeError("Cannot open MCP pipes.")
            result = request_replay(server.stdin, server.stdout)
            server.stdin.close()
            if server.wait() != 0:
                raise RuntimeError("MCP process failed.")
            return result
        finally:
            timeout.cancel()
            if server.poll() is None:
                server.kill()


def main() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory).resolve()
        quotes = record_review(root, download(*HUNT), download(*RULE))
        visible = replay(root, ["athf", "sigma"])
        if not visible or visible["decision"]["rationale"] != RATIONALE:
            raise RuntimeError("Missing training decision.")
        if {e["revision_id"]: e["quote"] for e in visible["evidence"]} != quotes:
            raise RuntimeError("Expected both pinned quotes.")
        if replay(root, ["athf"]) is not None:
            raise RuntimeError("The restricted case should be hidden.")
        sys.stdout.write(
            f"Both sources allowed: {quotes['athf-1']} and {quotes['sigma-1']}\n"
            f"ATHF only: null\nSimulated decision: {RATIONALE}\n"
        )


if __name__ == "__main__":
    main()
