"""Local, user-invoked Hermes command for the ZettelForge decision MCP reader."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Timer
from typing import Any, Protocol, TypeGuard

_VERSION = "2.13.1"
_PROTOCOL = "2024-11-05"
_TOOLS = {"zettelforge_decision_" + op for op in ("replay", "history", "traverse", "precedents")}
_UNAVAILABLE = "No case is available in this review scope."
_FAILED = "Review unavailable. Check the local reader version, journal and scope settings."


class CommandContext(Protocol):
    """Public subset of the Hermes plugin context used here."""

    def get_config(self, key: str) -> object: ...

    def register_command(self, name: str, **kwargs: object) -> None: ...


def _identifier(value: object) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and 1 <= len(value) <= 256
        and value == value.strip()
        and value.isprintable()
    )


def _local_path(value: object) -> Path:
    if not isinstance(value, str) or value.startswith(("//", "\\\\")):
        raise ValueError
    path = Path(value)
    if not path.is_absolute():
        raise ValueError
    return path


def _reader(ctx: CommandContext) -> tuple[Path, dict[str, str]]:
    python = _local_path(ctx.get_config("python"))
    root = _local_path(ctx.get_config("root"))
    if not re.fullmatch(r"python(?:3(?:\.\d+)?)?(?:\.exe)?", python.name.lower()):
        raise ValueError
    if not python.is_file() or root.is_symlink() or not (root / "decisions.sqlite3").is_file():
        raise ValueError
    tenant = ctx.get_config("tenant_id")
    domain = ctx.get_config("domain")
    ceiling = ctx.get_config("max_tlp")
    sources = ctx.get_config("source_ids")
    if (
        not _identifier(tenant)
        or not _identifier(domain)
        or not isinstance(ceiling, str)
        or ceiling not in ("CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED")
        or not isinstance(sources, list)
        or not all(_identifier(source) for source in sources)
    ):
        raise ValueError
    # Do not inherit credentials, Python overrides or an ambient decision profile.
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    env.update(
        ZETTELFORGE_MCP_DECISION_ROOT=str(root),
        ZETTELFORGE_MCP_DECISION_TENANT_ID=tenant,
        ZETTELFORGE_MCP_DECISION_DOMAIN=domain,
        ZETTELFORGE_MCP_DECISION_MAX_TLP=ceiling,
        ZETTELFORGE_MCP_DECISION_SOURCE_IDS=json.dumps(sources),
        HF_HUB_OFFLINE="1",
    )
    return python, env


def _exchange(process: subprocess.Popen[bytes], case_id: str) -> dict[str, Any] | None:
    reader, writer = process.stdout, process.stdin
    if reader is None or writer is None:
        raise ValueError

    def request(seq: int, method: str, **params: object) -> dict[str, Any]:
        packet = {"jsonrpc": "2.0", "id": seq, "method": method, "params": params}
        writer.write(json.dumps(packet).encode("ascii") + b"\n")
        writer.flush()
        line = reader.readline(1024 * 1024)
        if not line.endswith(b"\n"):
            raise ValueError
        response = json.loads(line)
        if response["jsonrpc"] != "2.0" or response["id"] != seq or "error" in response:
            raise ValueError
        return response["result"]

    hello = request(
        1,
        "initialize",
        protocolVersion=_PROTOCOL,
        capabilities={},
        clientInfo={"name": "zettelforge-review", "version": "0.1.0"},
    )
    if hello["protocolVersion"] != _PROTOCOL or hello["serverInfo"] != {
        "name": "zettelforge",
        "version": _VERSION,
    }:
        raise ValueError
    writer.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    inventory = request(2, "tools/list")
    tools = inventory["tools"]
    if (
        inventory.get("nextCursor")
        or len(tools) != len(_TOOLS)
        or {tool["name"] for tool in tools} != _TOOLS
    ):
        raise ValueError
    # Never send a case ID to a general memory server or to an unverified profile.
    reply = request(
        3, "tools/call", name="zettelforge_decision_replay", arguments={"case_id": case_id}
    )
    if reply.get("isError"):
        raise ValueError
    return json.loads(reply["content"][0]["text"])["replay"]


def _review(ctx: CommandContext, case_id: str) -> str:
    python, env = _reader(ctx)
    # v2.13.1 opens log files at import even in the read-only profile. Keep
    # those files and the child home away from the journal and the user's home.
    with TemporaryDirectory() as scratch:
        env.update(
            HOME=scratch,
            USERPROFILE=scratch,
            TEMP=scratch,
            TMP=scratch,
            TMPDIR=scratch,
            AMEM_DATA_DIR=scratch,
            ZETTELFORGE_DATA_DIR=scratch,
            ZETTELFORGE_LOG_LEVEL="INFO",
        )
        return _run_reader(python, env, case_id)


def _run_reader(python: Path, env: dict[str, str], case_id: str) -> str:
    with subprocess.Popen(  # noqa: S603 - fixed module and flags, trusted local interpreter
        [str(python), "-IB", "-m", "zettelforge.mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        cwd=env["HOME"],
    ) as process:
        watchdog = Timer(60, process.kill)
        watchdog.start()
        try:
            replay = _exchange(process, case_id)
            if process.stdin:
                process.stdin.close()
            if process.wait() != 0:
                raise ValueError
        finally:
            watchdog.cancel()
            if process.poll() is None:
                process.kill()
    if replay is None:
        return _UNAVAILABLE
    decision = replay["decision"]
    if decision["case_id"] != case_id:
        raise ValueError
    # Return identifiers and status only. Never echo quotes, rationales or the complete tool reply.
    return json.dumps(
        {
            "decision_revision": decision["revision_id"],
            "disposition": decision["disposition"],
            "pinned": [item["revision_id"] for item in replay["evidence"]],
            "applicable_at_decision": [item["revision_id"] for item in replay["current_evidence"]],
            "needs_review": replay["needs_review"],
            "reasons": replay["reasons"],
        },
        indent=2,
    )


def register(ctx: CommandContext) -> None:
    """Expose one explicit command to the classic CLI, with no autonomous tools."""

    def review(raw_args: str, *, platform: str = "") -> str:
        if platform != "cli":
            return "Use a dedicated local Hermes CLI session for case review."
        if not isinstance(raw_args, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}", raw_args
        ):
            return "Usage: /zfreview CASE_ID"
        try:
            return _review(ctx, raw_args)
        except (
            KeyError,
            IndexError,
            OSError,
            ValueError,
            TypeError,
            AttributeError,
            RecursionError,
        ):
            return _FAILED

    ctx.register_command(
        "zfreview",
        handler=review,
        description="Compare evidence revisions for one case in the local review scope.",
        args_hint="CASE_ID",
    )
