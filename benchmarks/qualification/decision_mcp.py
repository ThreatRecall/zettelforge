"""Spec 007 controls against a real local MCP server over stdio. No external data."""

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from .common import PREVIOUS, SPEC007_CANDIDATES, timing, write_result
from .decisions import identity

PREFIX = "zettelforge_decision_"
OPERATIONS = {"replay", "history", "traverse", "precedents"}
ORDINARY = {"remember", "recall", "synthesize", "entity", "graph", "stats", "sync"}
FORBIDDEN = b"hidden-canary"


@asynccontextmanager
async def session(root, version, **settings):
    """One fresh server per profile, importing exactly the measured checkout."""
    from zettelforge import __file__ as package_file

    env = {k: v for k, v in os.environ.items() if not k.startswith(("ZETTELFORGE_", "AMEM_"))}
    env.update(
        PYTHONPATH=str(Path(package_file).resolve().parents[1]),
        AMEM_DATA_DIR=str(root / "empty"),
        ZETTELFORGE_TELEMETRY_DIR=str(root / "telemetry"),
        ZETTELFORGE_EMBEDDING_PROVIDER="mock",
        ZETTELFORGE_LLM_PROVIDER="mock",
        ZETTELFORGE_ENRICHMENT_ENABLED="false",
    )
    env.update({"ZETTELFORGE_MCP_DECISION_" + k: v for k, v in settings.items()})
    pipe = asyncio.subprocess.PIPE
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "zettelforge.mcp",
        cwd=root,
        env=env,
        stdin=pipe,
        stdout=pipe,
        stderr=pipe,
    )
    stderr = asyncio.create_task(process.stderr.read())
    sequence = 0

    async def request(method, **params):
        nonlocal sequence
        sequence += 1
        msg = {"jsonrpc": "2.0", "id": sequence, "method": method, "params": params}
        process.stdin.write(json.dumps(msg).encode() + b"\n")
        await process.stdin.drain()
        line = await asyncio.wait_for(process.stdout.readline(), timeout=60)
        if not line or FORBIDDEN in line:
            raise RuntimeError("Missing response or restricted content on MCP stdout")
        response = json.loads(line)
        if response["jsonrpc"] != "2.0" or response["id"] != sequence:
            raise RuntimeError("Unexpected MCP envelope")
        return response["result"]

    async def call(operation, **arguments):
        name = operation if operation.startswith("zettelforge_") else PREFIX + operation
        result = await request("tools/call", name=name, arguments=arguments)
        (block,) = result["content"]
        payload = json.loads(block["text"])
        if block["type"] != "text" or result.get("isError", False) != ("error" in payload):
            raise RuntimeError("Unexpected MCP result")
        return payload

    try:
        hello = await request(
            "initialize",
            protocolVersion="2024-11-05",
            clientInfo={"name": "qualification", "version": "1"},
            capabilities={},
        )
        if hello["serverInfo"]["version"] != version:
            raise RuntimeError("Unexpected MCP product version")
        process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        tools = (await request("tools/list"))["tools"]
        yield {tool["name"] for tool in tools}, call
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=10)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise
        if process.returncode or FORBIDDEN in await stderr or await process.stdout.read():
            raise RuntimeError("Server exit, disclosure on stderr or unsolicited output")


def populate(directory):
    """All four cases share an endpoint and policy. Only one is authorized."""
    from zettelforge import Decision, DecisionMemory, Fact, SourceStatus

    start = datetime.now(UTC) - timedelta(days=6)
    verdict = start + timedelta(days=2)
    now = start
    memory = DecisionMemory(directory, tenant_id="lab", clock=lambda: now)
    feed = SourceStatus(
        source_id="policy",
        domain="cti",
        owner="owner",
        reconciled_at=start,
        refresh_seconds=14 * 86400,
        tlp="CLEAR",
    )
    memory.reconcile(feed)
    facts = []
    for key, domain, source, tlp in (
        ("open", "cti", "policy", "CLEAR"),
        ("hidden-canary-domain", "other", "policy", "CLEAR"),
        ("hidden-canary-tlp", "cti", "policy", "RED"),
        ("hidden-canary-source", "cti", "hidden-canary-feed", "CLEAR"),
    ):
        text = "Approval for " + key
        fact = Fact(
            domain=domain,
            source_id=source,
            fact_id=key,
            revision_id=key + "-v1",
            subject_type="asset",
            subject="mail",
            predicate="COVERED_BY",
            object_type="exception",
            object_value=key,
            reviewer="reviewer",
            quote_start=0,
            quote_end=len(text),
            valid_from=start,
            valid_until=start + timedelta(days=30),
            tlp=tlp,
        )
        memory.record_fact(fact, source_text=text)
        facts.append(fact)
    now = verdict
    for fact in facts:
        memory.record_decision(
            Decision(
                case_id=fact.fact_id,
                revision_id=fact.fact_id + "-d1",
                domain=fact.domain,
                disposition="closed",
                rationale="Reviewed " + fact.fact_id,
                analyst="analyst",
                policy_revision="p1",
                decided_at=verdict,
                evidence=(fact.revision_id,),
                exception_revision_id=fact.revision_id,
                tlp=fact.tlp,
            )
        )

    def correct():
        nonlocal now
        now = verdict + timedelta(days=2)
        text = "Approval ended before verdict"
        revision = facts[0].model_copy(
            update={
                "revision_id": "open-v2",
                "prior_revision_id": "open-v1",
                "valid_until": verdict - timedelta(days=1),
                "quote_end": len(text),
            }
        )
        memory.record_fact(revision, source_text=text)

    def revoke():
        nonlocal now
        now += timedelta(hours=1)
        memory.reconcile(feed.model_copy(update={"blocked": True, "reconciled_at": now}))

    return verdict.isoformat(), correct, revoke


async def probe(root, version):
    checks = {}
    async with session(root, version) as (tools, call):
        checks["default_inventory"] = tools == {"zettelforge_" + op for op in ORDINARY}
        if version in SPEC007_CANDIDATES:
            checks["default_replay_denied"] = "error" in await call("replay", case_id="open")

    directory = root / "journal"
    verdict, correct, revoke = populate(directory)
    settings = dict(ROOT=str(directory), DOMAIN="cti", MAX_TLP="CLEAR", SOURCE_IDS='["policy"]')
    if version == PREVIOUS:
        async with session(root, version, TENANT_ID="lab", **settings) as (configured, _):
            checks["no_decision_tools_when_configured"] = tools == configured
        return {"status": "unsupported", "checks": checks}
    async with session(root, version, TENANT_ID="wrong", **settings) as (tools, call):
        checks["tenant_mismatch"] = not tools and "error" in await call("replay", case_id="open")

    journal = directory / "decisions.sqlite3"
    before = journal.read_bytes()
    async with session(root, version, TENANT_ID="lab", **settings) as (tools, call):
        checks["restricted_inventory"] = tools == {PREFIX + op for op in OPERATIONS}
        checks["ordinary_write_denied"] = "error" in await call(
            "zettelforge_remember", content="unexpected write"
        )
        checks["override_denied"] = "error" in await call(
            "replay", case_id="hidden-canary-tlp", max_tlp="RED"
        )
        checks["naive_time_denied"] = "error" in await call(
            "replay", case_id="open", known_at="2026-01-01T00:00:00"
        )
        absent = await call("replay", case_id="missing")
        checks["missing_case"] = absent == {"replay": None}
        for key in ("source", "tlp", "domain"):
            case_id = "hidden-canary-" + key
            checks[key + "_denied"] = await call(
                "replay", case_id=case_id
            ) == absent and await call("history", case_id=case_id) == {
                "history": [],
                "truncated": False,
            }
        query = dict(case_id="open", known_at=verdict)
        historical = await call("replay", **query)
        item = historical["replay"]
        checks["pinned_evidence"] = (
            item["decision"]["revision_id"] == "open-d1"
            and [f["quote"] for f in item["evidence"]] == ["Approval for open"]
            and not item["needs_review"]
        )
        history = await call("history", **query)
        checks["visible_history"] = history == {"history": [item["decision"]], "truncated": False}
        policy = dict(policy_revision="p1")
        cases = await call("precedents", **policy)
        checks["visible_precedent"] = [p["decision"]["case_id"] for p in cases["precedents"]] == [
            "open"
        ] and not cases["truncated"]
        checks["initial_reads_preserve_journal"] = journal.read_bytes() == before
        correct()
        corrected = (await call("replay", case_id="open"))["replay"]
        checks["correction"] = (
            corrected["needs_review"]
            and "corrected" in corrected["reasons"]
            and corrected["current_evidence"] == []
            and [f["revision_id"] for f in corrected["evidence"]] == ["open-v1"]
            and (await call("precedents", **policy))["precedents"] == []
        )
        graph = dict(subject_type="asset", subject="mail", valid_at=verdict)
        original = await call("traverse", **graph, known_at=verdict)
        checks["two_clock_traversal"] = (
            [f["revision_id"] for f in original["edges"]] == ["open-v1"]
            and not original["truncated"]
            and (await call("traverse", **graph))["edges"] == []
        )
        samples = []
        for _ in range(100):
            start = time.perf_counter()
            response = await call("replay", **query)
            samples.append((time.perf_counter() - start) * 1000)
            if response != historical:
                raise RuntimeError("A known-at replay changed after correction")
        checks["stable_historical_replay"] = True
        revoke()
        checks["revocation_applies_in_session"] = (
            await call("replay", **query) == absent
            and (await call("history", **query))["history"] == []
            and (await call("traverse", **graph, known_at=verdict))["edges"] == []
        )
    return {"status": "measured", "checks": checks, "historical_replay": timing(samples)}


def measure(root, expected):
    if expected not in (PREVIOUS, *SPEC007_CANDIDATES):
        raise ValueError("Expected the Spec 007 baseline or candidate")
    meta = identity(expected)
    result = asyncio.run(probe(root.resolve(), expected))
    return {
        "runtime": meta,
        "scope": (
            "Default and configured tool discovery over local stdio. No replay or timings."
            if expected == PREVIOUS
            else "Synthetic journal, four cases. Local stdio JSON-RPC round trips including serialization. Warmed historical replay excludes startup. No analyst judgments."
        ),
        "decision_mcp": result,
        "failed_checks": sorted(k for k, v in result["checks"].items() if not v),
        "production_qualified": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-version", choices=(PREVIOUS, *SPEC007_CANDIDATES), required=True)
    args = parser.parse_args()
    with (
        tempfile.TemporaryDirectory(prefix="zf007-") as tmp,
        patch.dict(
            os.environ, AMEM_DATA_DIR=tmp, ZETTELFORGE_TELEMETRY_DIR=str(Path(tmp) / "logs")
        ),
    ):
        try:
            report = measure(Path(tmp), args.expect_version)
        finally:
            logging.shutdown()
    write_result(args.output, report)
    if report["failed_checks"]:
        raise SystemExit("MCP benchmark checks failed")


if __name__ == "__main__":
    main()
