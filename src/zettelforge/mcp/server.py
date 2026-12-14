"""ZettelForge MCP server implementation — JSON-RPC 2.0 over stdio."""

import json
import os
import sys
import threading
import time

from zettelforge import MemoryManager, __version__
from zettelforge.mcp.decisions import DecisionProfile, decision_profile
from zettelforge.synthesis_validator import get_synthesis_validator

# SQLite is the v2.2.0 community default; honour any caller-provided override.
# Setting this at import time (before MemoryManager is ever instantiated) keeps
# `from zettelforge.mcp import TOOLS` side-effect free while still ensuring the
# backend defaults to sqlite when the server actually runs.
os.environ.setdefault("ZETTELFORGE_BACKEND", "sqlite")

_mm: MemoryManager | None = None
_mm_lock = threading.Lock()


def get_mm() -> MemoryManager:
    """Return the process-wide MemoryManager, instantiating on first call.

    Deliberately lazy: importing ``zettelforge.mcp`` to inspect ``TOOLS`` or
    pull in ``run_stdio`` should not spin up a backend or start the
    enrichment worker thread. The cost is paid on the first tool call (or
    the first JSON-RPC request in ``run_stdio``).
    """
    global _mm
    if _mm is None:
        with _mm_lock:
            if _mm is None:
                _mm = MemoryManager()
    return _mm


def handle_tool_call(name: str, arguments: dict) -> dict:
    """Route MCP tool calls to ZettelForge methods."""
    return _dispatch(name, arguments, decision_profile())


def _dispatch(name: str, arguments: dict, profile: DecisionProfile | None) -> dict:
    # A decision client must not bypass scope via ordinary recall, graph,
    # synthesis or aliases. Only the default profile opens a MemoryManager.
    if profile is not None:
        return profile.call(name, arguments)
    if not isinstance(name, str) or not isinstance(arguments, dict):
        return {"error": "Invalid tool request."}

    # Backward compat: accept old threatrecall_* names.
    if name.startswith("threatrecall_"):
        name = name.replace("threatrecall_", "zettelforge_", 1)

    if name.startswith("zettelforge_decision_"):
        return {"error": "Tool unavailable."}
    mm = get_mm()

    if name == "zettelforge_remember":
        content = arguments.get("content", "")
        domain = arguments.get("domain", "cti")
        source = arguments.get("source", "mcp")
        evolve = arguments.get("evolve", True)
        note, status = mm.remember(
            content,
            source_type="mcp",
            source_ref=source,
            domain=domain,
            evolve=evolve,
            tlp=arguments.get("tlp"),
        )
        return {
            "note_id": note.id if note else None,
            "status": status,
            "tlp": note.metadata.tlp if note else None,
            "entities": note.semantic.entities[:10] if note else [],
        }

    elif name == "zettelforge_recall":
        query = arguments.get("query", "")
        k = arguments.get("k", 10)
        domain = arguments.get("domain")
        exclude_superseded = arguments.get("exclude_superseded", True)
        max_tlp = arguments.get("max_tlp")
        start = time.perf_counter()
        recall_kwargs = {
            "domain": domain,
            "k": k,
            "exclude_superseded": exclude_superseded,
        }
        if max_tlp is not None:
            recall_kwargs["max_tlp"] = max_tlp
        results = mm.recall(query, **recall_kwargs)
        latency = time.perf_counter() - start
        return {
            "results": [
                {
                    "id": n.id,
                    "content": n.content.raw[:500],
                    "context": n.semantic.context,
                    "entities": n.semantic.entities[:10],
                    "tier": n.metadata.tier,
                    "confidence": n.metadata.confidence,
                    "source_ref": n.content.source_ref,
                    "created_at": n.created_at,
                    "tlp": n.metadata.tlp,
                    "memory_tier": n.metadata.memory_tier,
                    "salience_score": n.metadata.salience_score,
                    "superseded_by": n.links.superseded_by,
                }
                for n in results
            ],
            "count": len(results),
            "latency_ms": round(latency * 1000),
        }

    elif name == "zettelforge_synthesize":
        query = arguments.get("query", "")
        fmt = arguments.get("format", "direct_answer")
        max_tlp = arguments.get("max_tlp")
        synth_kwargs = {"format": fmt, "k": 10}
        if max_tlp is not None:
            synth_kwargs["max_tlp"] = max_tlp
        if arguments.get("domain") is not None:
            synth_kwargs["domain"] = arguments["domain"]
        result = mm.synthesize(query, **synth_kwargs)
        meta = result.get("metadata", {})
        sources = result.get("sources", [])
        validation = result.get("citation_verification")
        if validation is None:
            # Legacy managers return the retrieved records outside the model's
            # synthesis object. Never take a receipt from tool arguments.
            validation = get_synthesis_validator().citation_report(
                result, retrieved_note_ids={s["note_id"] for s in sources if s.get("note_id")}
            )
        return {
            "synthesis": result.get("synthesis", {}),
            "sources_count": meta.get("sources_count", len(sources)),
            "sources": sources,
            "citation_verification": {
                key: validation[key] for key in ("status", "unknown_ids", "cited_ids")
            },
            "citation_scope": validation["scope"],
            "claim_support": validation["claim_support"],
            "tlp": meta.get("tlp", ""),
        }

    elif name == "zettelforge_entity":
        entity_type = arguments.get("type", "actor")
        value = arguments.get("value", "")
        k = arguments.get("k", 5)
        max_tlp = arguments.get("max_tlp")
        entity_kwargs = {"k": k}
        if max_tlp is not None:
            entity_kwargs["max_tlp"] = max_tlp
        if entity_type in ("actor", "intrusion_set"):
            results = mm.recall_actor(value, **entity_kwargs)
        else:
            results = mm.recall_entity(entity_type, value, **entity_kwargs)
        return {
            "results": [
                {
                    "id": n.id,
                    "content": n.content.raw[:300],
                    "tier": n.metadata.tier,
                    "source_ref": n.content.source_ref,
                    "created_at": n.created_at,
                    "tlp": n.metadata.tlp,
                    "memory_tier": n.metadata.memory_tier,
                }
                for n in results
            ],
            "count": len(results),
        }

    elif name == "zettelforge_graph":
        entity_type = arguments.get("type", "actor")
        value = arguments.get("value", "")
        max_depth = arguments.get("max_depth", 2)
        max_tlp = arguments.get("max_tlp")
        graph_kwargs: dict = {"max_depth": max_depth}
        if max_tlp is not None:
            graph_kwargs["max_tlp"] = max_tlp
        if arguments.get("at_time"):
            graph_kwargs["at_time"] = arguments["at_time"]
        paths = mm.traverse_graph(entity_type, value, **graph_kwargs)
        return {
            "paths": [
                [
                    {
                        "from": s["from_value"],
                        "rel": s["relationship"],
                        "to": s["to_value"],
                        "note_id": s.get("note_id", ""),
                        "edge_type": s.get("edge_type", ""),
                        "edge_properties": s.get("edge_properties", {}),
                    }
                    for s in path
                ]
                for path in paths[:20]
            ],
            "count": len(paths),
        }

    elif name == "zettelforge_stats":
        s = mm.get_stats()
        return {
            "version": __version__,
            "total_notes": s.get("total_notes", 0),
            "retrievals": s.get("retrievals", 0),
            "entity_index": s.get("entity_index", {}),
        }

    elif name == "zettelforge_sync":
        from zettelforge.edition import is_enterprise

        if not is_enterprise():
            return {"error": "OpenCTI sync requires the zettelforge-enterprise package."}
        try:
            from zettelforge_enterprise.opencti_sync import sync_opencti

            limit = arguments.get("limit", 20)
            result = sync_opencti(mm, limit=limit, use_extraction=False)
            if isinstance(result, dict):
                return result
            return {"error": "Unexpected OpenCTI sync response."}
        except Exception:
            return {"error": "OpenCTI sync failed."}

    else:
        return {"error": f"Unknown tool: {name}"}


# ── MCP Protocol (stdio JSON-RPC) ───────────────────────────────────────────

TOOLS = [
    {
        "name": "zettelforge_remember",
        "description": "Store threat intelligence in ZettelForge memory. Extracts entities (CVEs, actors, tools) and adds to knowledge graph. With evolve=true (default), uses LLM to compare against existing notes and decide whether to add, update, or supersede.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "The threat intelligence text to store",
                },
                "domain": {
                    "type": "string",
                    "description": "Domain: cti, incident, general",
                    "default": "cti",
                },
                "source": {"type": "string", "description": "Source reference", "default": "mcp"},
                "tlp": {
                    "type": "string",
                    "description": "Source sharing marking, for example TLP:AMBER+STRICT.",
                },
                "evolve": {
                    "type": "boolean",
                    "description": "Enable memory evolution: LLM compares against existing notes and decides ADD/UPDATE/DELETE/NOOP. Slower but prevents duplicate/stale knowledge.",
                    "default": True,
                },
            },
            "required": ["content"],
        },
    },
    {
        "name": "zettelforge_recall",
        "description": "Search ZettelForge memory using blended vector + graph retrieval. Returns ranked results with entities, confidence, tier, and provenance.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural language search query (e.g., 'What tools does APT28 use?')",
                },
                "k": {"type": "integer", "description": "Max results to return", "default": 10},
                "domain": {"type": "string", "description": "Filter by domain (optional)"},
                "exclude_superseded": {
                    "type": "boolean",
                    "description": "Exclude notes superseded by newer intelligence (default: true)",
                    "default": True,
                },
                "max_tlp": {
                    "type": "string",
                    "description": "Optional maximum TLP sensitivity (TLP:CLEAR, TLP:GREEN, TLP:AMBER, TLP:AMBER+STRICT, TLP:RED)",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "zettelforge_synthesize",
        "description": "Generate an answer with source excerpts and offsets. Citation verification checks retrieved note IDs. Claim support requires independent review.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Question to answer from memory"},
                "domain": {"type": "string", "description": "Restrict evidence to one domain"},
                "format": {
                    "type": "string",
                    "description": "Output format",
                    "default": "direct_answer",
                    "enum": [
                        "direct_answer",
                        "synthesized_brief",
                        "timeline_analysis",
                        "relationship_map",
                    ],
                },
                "max_tlp": {
                    "type": "string",
                    "description": "Optional maximum TLP sensitivity for source notes",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "zettelforge_entity",
        "description": "Fast entity lookup by CTI, IOC, or conversational entity type. Actor/intrusion_set queries resolve aliases automatically.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "description": "Entity type",
                    "enum": [
                        "actor",
                        "intrusion_set",
                        "cve",
                        "tool",
                        "campaign",
                        "attack_pattern",
                        "sigma_rule",
                        "yara_rule",
                        "ipv4",
                        "ipv6",
                        "cidr",
                        "asn",
                        "domain",
                        "url",
                        "md5",
                        "sha1",
                        "sha256",
                        "email",
                        "person",
                        "location",
                        "organization",
                    ],
                },
                "value": {
                    "type": "string",
                    "description": "Entity value (e.g., 'apt28', 'CVE-2024-3094', 'T1059')",
                },
                "k": {"type": "integer", "description": "Max results", "default": 5},
                "max_tlp": {
                    "type": "string",
                    "description": "Optional maximum TLP sensitivity",
                },
            },
            "required": ["type", "value"],
        },
    },
    {
        "name": "zettelforge_graph",
        "description": "Traverse the STIX 2.1 knowledge graph from an entity. Shows relationships: uses, targets, attributed-to, etc.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "description": "Starting entity type"},
                "value": {"type": "string", "description": "Starting entity value"},
                "at_time": {"type": "string", "description": "ISO 8601 time for edge validity."},
                "max_depth": {
                    "type": "integer",
                    "description": "Max traversal depth",
                    "default": 2,
                },
                "max_tlp": {
                    "type": "string",
                    "description": "Optional maximum TLP sensitivity for traversed graph edges",
                },
            },
            "required": ["type", "value"],
        },
    },
    {
        "name": "zettelforge_stats",
        "description": "Get ZettelForge memory system statistics: total notes, entity counts, retrieval count.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "zettelforge_sync",
        "description": "Trigger sync from OpenCTI — pulls latest reports, indicators, threat actors, malware, and vulnerabilities.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Max objects per type", "default": 20},
            },
        },
    },
]


def run_stdio() -> None:
    """Run MCP server over stdio (JSON-RPC 2.0)."""
    profile = decision_profile()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            msg = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(msg, dict):
            continue

        method = msg.get("method", "")
        msg_id = msg.get("id")
        params = msg.get("params", {})

        if method == "initialize":
            response = {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "zettelforge", "version": __version__},
                },
            }

        elif method == "tools/list":
            response = {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"tools": profile.tools if profile is not None else TOOLS},
            }

        elif method == "tools/call":
            tool_name = params.get("name", "") if isinstance(params, dict) else ""
            tool_args = params.get("arguments", {}) if isinstance(params, dict) else {}
            try:
                result = _dispatch(tool_name, tool_args, profile)
                response = {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps(result, indent=2, default=str)}
                        ],
                        **({"isError": True} if "error" in result else {}),
                    },
                }
            except Exception as e:
                message = "Decision store unavailable." if profile is not None else str(e)
                response = {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": message})}],
                        "isError": True,
                    },
                }

        elif method == "notifications/initialized":
            continue  # No response needed

        else:
            response = {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Unknown method: {method}"},
            }

        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()
