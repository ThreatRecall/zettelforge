"""
NetAPI collector tests (RFC-016 §5).

Fully mocked: the collector is driven through its ``_fetch`` seam or a fake
``httpx.Client``, so the live API is never contacted. Covers the free
compromised-check path, the keyed lookup-ip / lookup-domain paths, the
fail-closed behaviour without a key, the new ``Blocklist`` / ``listed_in``
ontology entries and persistence through the executor.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import httpx
import pytest

from zettelforge.knowledge_graph import KnowledgeGraph
from zettelforge.ontology import ENTITY_TYPES, OntologyValidator
from zettelforge.osint.collectors.infrastructure import netapi_collector
from zettelforge.osint.executor import run_osint_collection
from zettelforge.osint.transform_registry import TRANSFORM_REGISTRY

LISTED_DOMAIN = {
    "value": "evil.example",
    "type": "domain",
    "listed_now": True,
    "listed_ever": True,
    "matched_value": "evil.example",
    "first_seen": "2019-12-18",
    "last_seen": "2026-12-17 16:11:37 UTC",
    "block_reason": "NetAPI: sinkholed malware domain",
    "threat_type": "sinkhole-ns",
    "registrar": None,
}

LISTED_IP = {
    "value": "203.0.113.7",
    "type": "ip",
    "listed_now": True,
    "listed_ever": True,
    "matched_value": "203.0.113.7",
    "first_seen": "2026-10-31",
    "last_seen": "2026-12-17 09:00:40 UTC",
    "block_reason": "NetAPI network sensors: service exploit",
    "threat_type": None,
}

NOT_LISTED = {
    "value": "example.org",
    "type": "domain",
    "listed_now": False,
    "listed_ever": False,
    "matched_value": None,
    "first_seen": None,
    "last_seen": None,
    "block_reason": None,
    "threat_type": None,
}

LOOKUP_IP = {
    "ip": "8.8.4.4",
    "found": True,
    "total": 3,
    "network": {"asn": 15169, "name": "Google LLC"},
    "country": "US",
    "domains": [
        {"domain": "Alpha.Example", "hostname": "web.alpha.example", "in_compromised_feed": False},
        {"domain": "bad.example", "hostname": None, "in_compromised_feed": True},
        {"domain": "alpha.example", "in_compromised_feed": False},
        {"hostname": "missing-domain"},
    ],
}

LOOKUP_DOMAIN = {
    "domain": "github.com",
    "tld": "com",
    "found": True,
    "dns": ["dns1.p08.nsone.net", "DNS2.p08.nsone.net."],
    "ip": "140.82.121.3",
    "network": {"asn": 36459, "name": "GitHub, Inc."},
    "registrar": {"id": 292, "name": "MarkMonitor Inc."},
}


def _fake_fetch(answers: dict[str, dict[str, Any] | None]) -> Any:
    calls: list[tuple[str, dict[str, str], str | None]] = []

    def fetch(
        method: str, params: dict[str, str], api_key: str | None = None
    ) -> dict[str, Any] | None:
        calls.append((method, params, api_key))
        return answers.get(method)

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


# ---------------------------------------------------------------------------
# Ontology and registry
# ---------------------------------------------------------------------------


def test_blocklist_entity_registered() -> None:
    assert "Blocklist" in ENTITY_TYPES


@pytest.mark.parametrize("from_type", ["DomainName", "IPv4Address", "IPv6Address", "URL"])
def test_listed_in_validates(from_type: str) -> None:
    ok, errs = OntologyValidator().validate_relation(from_type, "listed_in", "Blocklist")
    assert ok, errs


def test_listed_in_rejects_wrong_source() -> None:
    ok, _ = OntologyValidator().validate_relation("EmailAddress", "listed_in", "Blocklist")
    assert not ok


def test_registry_finds_netapi_for_domain_and_ipv4() -> None:
    for input_type in ("DomainName", "IPv4Address"):
        names = {meta.name for meta, _fn in TRANSFORM_REGISTRY.find_by_input(input_type)}
        assert "netapi_collector" in names


# ---------------------------------------------------------------------------
# compromised-check (no key)
# ---------------------------------------------------------------------------


def test_listed_domain_emits_listed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NETAPI_API_KEY", raising=False)
    fetch = _fake_fetch({"compromised-check": LISTED_DOMAIN})
    with patch.object(netapi_collector, "_fetch", fetch):
        out = netapi_collector.collect("DomainName", "Evil.Example.")

    assert fetch.calls == [("compromised-check", {"value": "evil.example"}, None)]
    assert len(out) == 1
    tup = out[0]
    assert tup.output_entity_type == "Blocklist"
    assert tup.output_value == "netapi-compromised-domains"
    assert tup.edge_type == "listed_in"
    assert tup.from_entity_type == "DomainName"
    assert tup.output_props["name"] == "NetAPI compromised domains"
    assert tup.edge_props == {
        "listed_now": True,
        "first_seen": "2019-12-18",
        "last_seen": "2026-12-17 16:11:37 UTC",
        "block_reason": "NetAPI: sinkholed malware domain",
        "threat_type": "sinkhole-ns",
        "matched_value": "evil.example",
    }


def test_listed_ip_points_to_ip_blocklist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NETAPI_API_KEY", raising=False)
    fetch = _fake_fetch({"compromised-check": LISTED_IP})
    with patch.object(netapi_collector, "_fetch", fetch):
        out = netapi_collector.collect("IPv4Address", "8.8.8.8")

    assert [t.output_value for t in out] == ["netapi-compromised-ips"]
    assert out[0].from_entity_type == "IPv4Address"
    assert "threat_type" not in out[0].edge_props


def test_not_listed_emits_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NETAPI_API_KEY", raising=False)
    with patch.object(netapi_collector, "_fetch", _fake_fetch({"compromised-check": NOT_LISTED})):
        assert netapi_collector.collect("DomainName", "example.org") == []


def test_non_global_ip_is_not_sent() -> None:
    fetch = _fake_fetch({})
    with patch.object(netapi_collector, "_fetch", fetch):
        assert netapi_collector.collect("IPv4Address", "192.168.1.10") == []
        assert netapi_collector.collect("IPv4Address", "not-an-ip") == []
    assert fetch.calls == []


def test_unsupported_input_returns_empty() -> None:
    assert netapi_collector.collect("EmailAddress", "a@b.example") == []


def test_without_key_lookups_are_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NETAPI_API_KEY", raising=False)
    fetch = _fake_fetch({"compromised-check": NOT_LISTED})
    with patch.object(netapi_collector, "_fetch", fetch):
        netapi_collector.collect("DomainName", "github.com")
        netapi_collector.collect("IPv4Address", "8.8.4.4")
    assert [call[0] for call in fetch.calls] == ["compromised-check", "compromised-check"]


# ---------------------------------------------------------------------------
# lookup-ip / lookup-domain (key)
# ---------------------------------------------------------------------------


def test_lookup_ip_emits_hosted_domains_and_asn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETAPI_API_KEY", "test-key")
    fetch = _fake_fetch({"compromised-check": NOT_LISTED, "lookup-ip": LOOKUP_IP})
    with patch.object(netapi_collector, "_fetch", fetch):
        out = netapi_collector.collect("IPv4Address", "8.8.4.4")

    assert fetch.calls[1] == ("lookup-ip", {"ip": "8.8.4.4"}, "test-key")
    hosts = [t for t in out if t.edge_type == "hosts"]
    assert [t.output_value for t in hosts] == ["alpha.example", "bad.example"]
    assert all(t.from_entity_type == "IPv4Address" for t in hosts)

    listed = [t for t in out if t.edge_type == "listed_in"]
    assert len(listed) == 1
    assert listed[0].from_entity_type == "DomainName"
    assert listed[0].edge_props == {"domain": "bad.example", "listed_now": True}

    asn = [t for t in out if t.edge_type == "part_of_as"]
    assert len(asn) == 1
    assert asn[0].output_value == "15169"
    assert asn[0].output_props == {"number": 15169, "name": "Google LLC"}


def test_lookup_domain_emits_ip_ns_and_asn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETAPI_API_KEY", "test-key")
    fetch = _fake_fetch({"compromised-check": NOT_LISTED, "lookup-domain": LOOKUP_DOMAIN})
    with patch.object(netapi_collector, "_fetch", fetch):
        out = netapi_collector.collect("DomainName", "GitHub.com")

    assert fetch.calls[1] == ("lookup-domain", {"domain": "github.com"}, "test-key")
    by_edge = {(t.edge_type, t.output_value) for t in out}
    assert by_edge == {
        ("resolves_to", "140.82.121.3"),
        ("ns_for", "dns1.p08.nsone.net"),
        ("ns_for", "dns2.p08.nsone.net"),
        ("part_of_as", "36459"),
    }
    asn = next(t for t in out if t.edge_type == "part_of_as")
    # The IP is neither seed nor output: the executor reads it from edge_props.
    assert asn.edge_props == {"ip": "140.82.121.3"}


def test_lookup_domain_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETAPI_API_KEY", "test-key")
    answers: dict[str, dict[str, Any] | None] = {
        "compromised-check": NOT_LISTED,
        "lookup-domain": {"domain": "nope.example", "found": False},
    }
    with patch.object(netapi_collector, "_fetch", _fake_fetch(answers)):
        assert netapi_collector.collect("DomainName", "nope.example") == []


# ---------------------------------------------------------------------------
# HTTP seam
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _fake_client(response: _FakeResponse, seen: list[dict[str, Any]]) -> type:
    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def get(self, url: str, **kwargs: Any) -> _FakeResponse:
            seen.append({"url": url, **kwargs})
            return response

    return FakeClient


def test_fetch_sends_key_only_in_header() -> None:
    seen: list[dict[str, Any]] = []
    client = _fake_client(_FakeResponse(200, LOOKUP_IP), seen)
    with patch.object(netapi_collector.httpx, "Client", client):
        assert netapi_collector._fetch("lookup-ip", {"ip": "8.8.4.4"}, "test-key") == LOOKUP_IP

    assert seen[0]["url"] == "https://netapi.com/api-json/"
    assert seen[0]["params"] == {"method": "lookup-ip", "ip": "8.8.4.4"}
    assert seen[0]["headers"]["Authorization"] == "Bearer test-key"
    assert "test-key" not in str(seen[0]["params"])


def test_fetch_without_key_sends_no_authorization() -> None:
    seen: list[dict[str, Any]] = []
    client = _fake_client(_FakeResponse(200, NOT_LISTED), seen)
    with patch.object(netapi_collector.httpx, "Client", client):
        netapi_collector._fetch("compromised-check", {"value": "example.org"})
    assert "Authorization" not in seen[0]["headers"]


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "missing_token"), (429, "rate_limited"), (403, "invalid_token")],
)
def test_fetch_logs_api_error_code_without_key(status: int, code: str) -> None:
    body = {"error": {"code": code, "message": "x"}}
    client = _fake_client(_FakeResponse(status, body), [])
    with (
        patch.object(netapi_collector.httpx, "Client", client),
        patch.object(netapi_collector._logger, "warning") as warning,
    ):
        assert netapi_collector._fetch("lookup-ip", {"ip": "8.8.4.4"}, "secret-key") is None

    assert warning.call_args.args == ("netapi_collector_http_error",)
    assert warning.call_args.kwargs["status_code"] == status
    assert warning.call_args.kwargs["error_code"] == code
    assert "secret-key" not in str(warning.call_args)


def test_fetch_handles_transport_error_and_bad_json() -> None:
    class RaisingClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> RaisingClient:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def get(self, url: str, **kwargs: Any) -> Any:
            raise httpx.ConnectError("down", request=httpx.Request("GET", url))

    with patch.object(netapi_collector.httpx, "Client", RaisingClient):
        assert netapi_collector._fetch("compromised-check", {"value": "x.example"}) is None

    bad_json = _fake_client(_FakeResponse(200, ValueError("no json")), [])
    with patch.object(netapi_collector.httpx, "Client", bad_json):
        assert netapi_collector._fetch("compromised-check", {"value": "x.example"}) is None

    not_a_dict = _fake_client(_FakeResponse(200, ["unexpected"]), [])
    with patch.object(netapi_collector.httpx, "Client", not_a_dict):
        assert netapi_collector._fetch("compromised-check", {"value": "x.example"}) is None


# ---------------------------------------------------------------------------
# Executor persistence
# ---------------------------------------------------------------------------


def test_executor_persists_reverse_ip_and_listings(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NETAPI_API_KEY", "test-key")
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    fetch = _fake_fetch({"compromised-check": LISTED_IP, "lookup-ip": LOOKUP_IP})
    with patch.object(netapi_collector, "_fetch", fetch):
        result = run_osint_collection(
            "IPv4Address", "8.8.4.4", kg=kg, collector_names=["netapi_collector"]
        )

    assert result.error_count == 0, result.errors
    assert result.persisted_count == 5
    assert kg.get_node("Blocklist", "netapi-compromised-ips") is not None
    assert kg.get_node("Blocklist", "netapi-compromised-domains") is not None
    assert kg.get_node("DomainName", "bad.example") is not None
    assert kg.get_node("ASNumber", "15169") is not None
    edges = {(p.from_value, p.edge_type, p.to_value) for p in result.persisted}
    assert ("bad.example", "listed_in", "netapi-compromised-domains") in edges
    assert ("8.8.4.4", "listed_in", "netapi-compromised-ips") in edges
    assert ("8.8.4.4", "hosts", "alpha.example") in edges


def test_executor_persists_domain_lookup(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETAPI_API_KEY", "test-key")
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    fetch = _fake_fetch({"compromised-check": LISTED_DOMAIN, "lookup-domain": LOOKUP_DOMAIN})
    with patch.object(netapi_collector, "_fetch", fetch):
        result = run_osint_collection(
            "DomainName", "github.com", kg=kg, collector_names=["netapi_collector"]
        )

    assert result.error_count == 0, result.errors
    assert result.persisted_count == 5
    edges = {(p.from_value, p.edge_type, p.to_value) for p in result.persisted}
    assert ("github.com", "resolves_to", "140.82.121.3") in edges
    assert ("140.82.121.3", "part_of_as", "36459") in edges
    assert ("github.com", "listed_in", "netapi-compromised-domains") in edges


def test_lookup_ip_without_network_or_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETAPI_API_KEY", "test-key")
    answers: dict[str, dict[str, Any] | None] = {
        "compromised-check": None,
        "lookup-ip": {"ip": "8.8.4.4", "found": False, "network": {"name": "no asn"}},
    }
    with patch.object(netapi_collector, "_fetch", _fake_fetch(answers)):
        assert netapi_collector.collect("IPv4Address", "8.8.4.4") == []
