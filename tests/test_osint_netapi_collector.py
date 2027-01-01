"""
NetAPI collector tests (RFC-016 §5).

Fully mocked: the collector is driven through its ``_fetch`` seam or an
``httpx.MockTransport``, so the live API is never contacted. Covers the consent
gate, the values that may leave the machine, the binding of every answer to the
requested value and type, the size and count limits, the content of the logs,
the ``Blocklist`` / ``listed_in`` ontology entries and persistence through the
executor, including answers that must not be persisted.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from zettelforge.knowledge_graph import KnowledgeGraph
from zettelforge.ontology import ENTITY_TYPES, OntologyValidator
from zettelforge.osint.collectors.infrastructure import netapi_collector
from zettelforge.osint.executor import run_osint_collection
from zettelforge.osint.transform_registry import TRANSFORM_REGISTRY

FLAG = netapi_collector.ENABLE_FLAG
KEY = netapi_collector.API_KEY_ENV


def _listed_domain(value: str = "example.com", **changes: Any) -> dict[str, Any]:
    return {
        "value": value,
        "type": "domain",
        "listed_now": True,
        "listed_ever": True,
        "matched_value": value,
        "first_seen": "2019-12-18",
        "last_seen": "2026-12-17 16:11:37 UTC",
        "block_reason": "NetAPI: sinkholed malware domain",
        "threat_type": "sinkhole-ns",
        "registrar": None,
        **changes,
    }


def _listed_ip(value: str = "8.8.4.4", **changes: Any) -> dict[str, Any]:
    return {
        "value": value,
        "type": "ip",
        "listed_now": True,
        "listed_ever": True,
        "matched_value": value,
        "first_seen": "2026-10-31",
        "last_seen": "2026-12-17 09:00:40 UTC",
        "block_reason": "NetAPI network sensors: service exploit",
        "threat_type": None,
        **changes,
    }


def _not_listed(value: str, value_type: str = "domain") -> dict[str, Any]:
    return {
        "value": value,
        "type": value_type,
        "listed_now": False,
        "listed_ever": False,
        "matched_value": None,
        "first_seen": None,
        "last_seen": None,
        "block_reason": None,
        "threat_type": None,
    }


def _lookup_ip(ip: str = "8.8.4.4", **changes: Any) -> dict[str, Any]:
    return {
        "ip": ip,
        "found": True,
        "total": 3,
        "network": {"asn": 15169, "name": "Google LLC"},
        "country": "US",
        "domains": [
            {"domain": "Example.NET", "hostname": "web.example.net", "in_compromised_feed": False},
            {"domain": "example.org", "hostname": None, "in_compromised_feed": True},
            {"domain": "example.net", "in_compromised_feed": False},
            {"hostname": "missing-domain"},
            {"domain": "not a domain"},
        ],
        **changes,
    }


def _lookup_domain(domain: str = "example.com", **changes: Any) -> dict[str, Any]:
    return {
        "domain": domain,
        "tld": "com",
        "found": True,
        "dns": ["a.iana-servers.net", "B.iana-servers.net.", "a.iana-servers.net"],
        "ip": "140.82.121.3",
        "network": {"asn": 36459, "name": "GitHub, Inc."},
        "registrar": {"id": 376, "name": "RESERVED"},
        **changes,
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


def _collect(
    answers: dict[str, dict[str, Any] | None], entity_type: str, value: str
) -> tuple[list[Any], list[Any]]:
    """Run the collector on mocked answers. Returns (tuples, calls)."""
    fetch = _fake_fetch(answers)
    with patch.object(netapi_collector, "_fetch", fetch):
        out = netapi_collector.collect(entity_type, value)
    return out, fetch.calls


@pytest.fixture
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator agreed to send seeds to NetAPI. No API key."""
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.delenv(KEY, raising=False)


@pytest.fixture
def keyed(enabled: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Consent plus an API key."""
    monkeypatch.setenv(KEY, "test-key")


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
# Consent
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag", [None, "", "0", "false", "no", "off"])
@pytest.mark.parametrize("api_key", [None, "test-key"])
def test_nothing_is_sent_without_consent(
    monkeypatch: pytest.MonkeyPatch, flag: str | None, api_key: str | None
) -> None:
    for name, value in ((FLAG, flag), (KEY, api_key)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    answers = {"compromised-check": _listed_domain(), "lookup-domain": _lookup_domain()}
    for entity_type, seed in (("DomainName", "example.com"), ("IPv4Address", "8.8.4.4")):
        out, calls = _collect(answers, entity_type, seed)
        assert out == []
        assert calls == []


@pytest.mark.parametrize("persist", [True, False])
def test_executor_sends_nothing_without_consent(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, persist: bool
) -> None:
    monkeypatch.delenv(FLAG, raising=False)
    monkeypatch.setenv(KEY, "test-key")
    fetch = _fake_fetch({"compromised-check": _listed_domain()})
    with patch.object(netapi_collector, "_fetch", fetch):
        result = run_osint_collection(
            "DomainName",
            "example.com",
            kg=KnowledgeGraph(data_dir=str(tmp_path)),
            collector_names=["netapi_collector"],
            persist=persist,
        )
    assert result.collectors_run == ["netapi_collector"]
    assert result.tuples_collected == 0
    assert result.error_count == 0
    assert fetch.calls == []


@pytest.mark.parametrize("flag", ["1", "true", "TRUE", "yes", " 1 "])
def test_consent_values(enabled: None, monkeypatch: pytest.MonkeyPatch, flag: str) -> None:
    monkeypatch.setenv(FLAG, flag)
    _out, calls = _collect({}, "DomainName", "example.com")
    assert [call[0] for call in calls] == ["compromised-check"]


# ---------------------------------------------------------------------------
# Only public values leave the machine
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "domain",
    [
        "intranet",
        "dc01.corp",
        "kubernetes.default.svc",
        "svc.cluster.local",
        "files.workgroup",
        "router.home",
        "printer.local",
        "db.internal",
        "host.lan",
        "service.onion",
        "evil.example",
        "build.test",
        "1.0.168.192.in-addr.arpa",
        "192.168.1.10",
        "8.8.4.4",
        "bücher.de",
        "a_b.example.com",
        "-a.example.com",
        "a..example.com",
        "user@example.com",
        "https://example.com/",
        f"{'a' * 64}.com",
        ".".join(["a" * 60] * 5) + ".com",
        "",
    ],
)
def test_non_public_domain_is_not_sent(keyed: None, domain: str) -> None:
    out, calls = _collect({}, "DomainName", domain)
    assert out == []
    assert calls == []


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.1",
        "192.168.1.10",
        "172.16.0.5",
        "127.0.0.1",
        "169.254.10.1",
        "100.64.0.1",
        "203.0.113.7",
        "224.0.0.1",
        "0.0.0.0",  # noqa: S104 - a value under test, nothing binds to it
        "2001:4860:4860::8844",
        "not-an-ip",
        "",
    ],
)
def test_non_public_ip_is_not_sent(keyed: None, ip: str) -> None:
    out, calls = _collect({}, "IPv4Address", ip)
    assert out == []
    assert calls == []


def test_unsupported_input_returns_empty(keyed: None) -> None:
    out, calls = _collect({}, "EmailAddress", "a@example.com")
    assert out == []
    assert calls == []


# ---------------------------------------------------------------------------
# compromised-check (no key)
# ---------------------------------------------------------------------------


def test_listed_domain_emits_listed_in(enabled: None) -> None:
    out, calls = _collect({"compromised-check": _listed_domain()}, "DomainName", "Example.COM.")

    assert calls == [("compromised-check", {"value": "example.com"}, None)]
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
        "matched_value": "example.com",
    }


def test_subdomain_keeps_the_listed_parent(enabled: None) -> None:
    answer = _listed_domain("www.example.com", matched_value="example.com")
    out, _calls = _collect({"compromised-check": answer}, "DomainName", "www.example.com")
    assert [t.edge_props["matched_value"] for t in out] == ["example.com"]


def test_listed_ip_points_to_ip_blocklist(enabled: None) -> None:
    out, _calls = _collect({"compromised-check": _listed_ip()}, "IPv4Address", "8.8.4.4")
    assert [t.output_value for t in out] == ["netapi-compromised-ips"]
    assert out[0].from_entity_type == "IPv4Address"
    assert out[0].edge_props["matched_value"] == "8.8.4.4"
    assert "threat_type" not in out[0].edge_props


def test_not_listed_emits_nothing(enabled: None) -> None:
    out, _calls = _collect(
        {"compromised-check": _not_listed("example.com")}, "DomainName", "example.com"
    )
    assert out == []


def test_without_key_lookups_are_skipped(enabled: None) -> None:
    for entity_type, seed in (("DomainName", "example.com"), ("IPv4Address", "8.8.4.4")):
        _out, calls = _collect({}, entity_type, seed)
        assert [call[0] for call in calls] == ["compromised-check"]


def test_listing_fields_are_checked_and_capped(enabled: None) -> None:
    answer = _listed_domain(
        listed_now="yes",
        first_seen="yesterday",
        last_seen=20261217,
        block_reason="line one\nline two\x1b[31m" + "x" * 1000,
        threat_type={"nested": "object"},
    )
    out, _calls = _collect({"compromised-check": answer}, "DomainName", "example.com")
    props = out[0].edge_props
    assert set(props) == {"matched_value", "block_reason"}
    assert props["block_reason"].isprintable()
    assert len(props["block_reason"]) == netapi_collector.MAX_TEXT_LENGTH


# ---------------------------------------------------------------------------
# lookup-ip / lookup-domain (key)
# ---------------------------------------------------------------------------


def test_lookup_ip_emits_hosted_domains_and_asn(keyed: None) -> None:
    out, calls = _collect(
        {"compromised-check": _not_listed("8.8.4.4", "ip"), "lookup-ip": _lookup_ip()},
        "IPv4Address",
        "8.8.4.4",
    )

    assert calls[1] == ("lookup-ip", {"ip": "8.8.4.4", "limit": "200"}, "test-key")
    hosts = [t for t in out if t.edge_type == "hosts"]
    assert [t.output_value for t in hosts] == ["example.net", "example.org"]
    assert all(t.from_entity_type == "IPv4Address" for t in hosts)

    listed = [t for t in out if t.edge_type == "listed_in"]
    assert len(listed) == 1
    assert listed[0].from_entity_type == "DomainName"
    assert listed[0].edge_props == {"domain": "example.org", "listed_now": True}

    asn = [t for t in out if t.edge_type == "part_of_as"]
    assert len(asn) == 1
    assert asn[0].output_value == "15169"
    assert asn[0].output_props == {"number": 15169, "name": "Google LLC"}


def test_lookup_ip_caps_hosted_domains(keyed: None) -> None:
    rows = [{"domain": f"host{i}.example.net"} for i in range(5000)]
    out, _calls = _collect({"lookup-ip": _lookup_ip(domains=rows)}, "IPv4Address", "8.8.4.4")
    hosts = [t for t in out if t.edge_type == "hosts"]
    assert len(hosts) == netapi_collector.MAX_HOSTED_DOMAINS


@pytest.mark.parametrize(
    "network", [None, [], {"name": "no asn"}, {"asn": True}, {"asn": "x"}, {"asn": 2**32}]
)
def test_lookup_ip_without_usable_network_or_domains(keyed: None, network: object) -> None:
    answer = _lookup_ip(found=False, network=network, domains=None)
    out, _calls = _collect({"lookup-ip": answer}, "IPv4Address", "8.8.4.4")
    assert out == []


def test_lookup_domain_emits_ip_ns_and_asn(keyed: None) -> None:
    out, calls = _collect(
        {"compromised-check": _not_listed("example.com"), "lookup-domain": _lookup_domain()},
        "DomainName",
        "Example.com",
    )

    assert calls[1] == ("lookup-domain", {"domain": "example.com"}, "test-key")
    assert [(t.edge_type, t.output_value) for t in out] == [
        ("resolves_to", "140.82.121.3"),
        ("ns_for", "a.iana-servers.net"),
        ("ns_for", "b.iana-servers.net"),
        ("part_of_as", "36459"),
    ]
    # The IP is neither seed nor output: the executor reads it from edge_props.
    assert out[-1].edge_props == {"ip": "140.82.121.3"}


def test_lookup_domain_caps_nameservers(keyed: None) -> None:
    answer = _lookup_domain(dns=[f"ns{i}.example.net" for i in range(500)])
    out, _calls = _collect({"lookup-domain": answer}, "DomainName", "example.com")
    names = [t for t in out if t.edge_type == "ns_for"]
    assert len(names) == netapi_collector.MAX_NAMESERVERS


def test_lookup_domain_not_found(keyed: None) -> None:
    out, _calls = _collect(
        {"lookup-domain": {"domain": "example.com", "found": False}}, "DomainName", "example.com"
    )
    assert out == []


# ---------------------------------------------------------------------------
# Answers about something else are never persisted
# ---------------------------------------------------------------------------

DOMAIN_MISMATCHES: dict[str, dict[str, dict[str, Any]]] = {
    "other domain": {"compromised-check": _listed_domain("example.net")},
    "other type": {"compromised-check": _listed_domain(type="ip")},
    "missing type": {"compromised-check": _listed_domain(type=None)},
    "missing value": {"compromised-check": _listed_domain(value=None)},
    "value is an address": {"compromised-check": _listed_ip()},
    "listing of another domain": {"compromised-check": _listed_domain(matched_value="example.net")},
    "listing of a lookalike": {"compromised-check": _listed_domain(matched_value="ample.com")},
    "listing of a subdomain": {"compromised-check": _listed_domain(matched_value="a.example.com")},
    "listing of a whole TLD": {"compromised-check": _listed_domain(matched_value="com")},
    "listing without a match": {"compromised-check": _listed_domain(matched_value=None)},
    "lookup of another domain": {"lookup-domain": _lookup_domain("example.net")},
    "lookup without a domain": {"lookup-domain": _lookup_domain(domain=None)},
}

IP_MISMATCHES: dict[str, dict[str, dict[str, Any]]] = {
    "other address": {"compromised-check": _listed_ip("8.8.8.8")},
    "other type": {"compromised-check": _listed_ip(type="domain")},
    "missing value": {"compromised-check": _listed_ip(value=None)},
    "value is a domain": {"compromised-check": _listed_domain()},
    "listing of another address": {"compromised-check": _listed_ip(matched_value="8.8.8.8")},
    "listing of a range": {"compromised-check": _listed_ip(matched_value="8.8.4.0/24")},
    "listing without a match": {"compromised-check": _listed_ip(matched_value=None)},
    "lookup of another address": {"lookup-ip": _lookup_ip("8.8.8.8")},
    "lookup without an address": {"lookup-ip": _lookup_ip(ip=None)},
}


@pytest.mark.parametrize(
    ("entity_type", "seed", "answers"),
    [
        *(
            pytest.param("DomainName", "example.com", answers, id=f"domain: {name}")
            for name, answers in DOMAIN_MISMATCHES.items()
        ),
        *(
            pytest.param("IPv4Address", "8.8.4.4", answers, id=f"ip: {name}")
            for name, answers in IP_MISMATCHES.items()
        ),
    ],
)
def test_mismatched_answer_is_not_persisted(
    tmp_path: Any,
    keyed: None,
    entity_type: str,
    seed: str,
    answers: dict[str, dict[str, Any] | None],
) -> None:
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    with (
        patch.object(netapi_collector, "_fetch", _fake_fetch(answers)),
        patch.object(netapi_collector._logger, "warning") as warning,
    ):
        result = run_osint_collection(
            entity_type, seed, kg=kg, collector_names=["netapi_collector"]
        )

    assert result.persisted == []
    assert result.tuples_collected == 0
    for blocklist in ("netapi-compromised-domains", "netapi-compromised-ips"):
        assert kg.get_node("Blocklist", blocklist) is None
    for value in ("example.net", "example.org"):
        assert kg.get_node("DomainName", value) is None
    for value in ("8.8.8.8", "140.82.121.3"):
        assert kg.get_node("IPv4Address", value) is None
    warning.assert_called_once_with("netapi_collector_answer_mismatch", method=next(iter(answers)))


def test_mismatched_lookup_does_not_spoil_a_good_check(tmp_path: Any, keyed: None) -> None:
    answers: dict[str, dict[str, Any] | None] = {
        "compromised-check": _listed_domain(),
        "lookup-domain": _lookup_domain("example.net"),
    }
    with patch.object(netapi_collector, "_fetch", _fake_fetch(answers)):
        result = run_osint_collection(
            "DomainName",
            "example.com",
            kg=KnowledgeGraph(data_dir=str(tmp_path)),
            collector_names=["netapi_collector"],
        )
    edges = [(p.from_value, p.edge_type, p.to_value) for p in result.persisted]
    assert edges == [("example.com", "listed_in", "netapi-compromised-domains")]


# ---------------------------------------------------------------------------
# HTTP seam
# ---------------------------------------------------------------------------


def _transport(handler: Callable[[httpx.Request], httpx.Response]) -> Any:
    """Patch ``httpx.Client`` so that it answers from ``handler`` instead of the network."""
    real_client = httpx.Client

    def client(**kwargs: Any) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    return patch.object(netapi_collector.httpx, "Client", client)


def test_fetch_sends_key_only_in_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_lookup_ip())

    with _transport(handler):
        answer = netapi_collector._fetch("lookup-ip", {"ip": "8.8.4.4"}, "test-key")

    assert answer == _lookup_ip()
    assert str(seen[0].url) == "https://netapi.com/api-json/?method=lookup-ip&ip=8.8.4.4"
    assert seen[0].headers["Authorization"] == "Bearer test-key"


def test_fetch_without_key_sends_no_authorization() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_not_listed("example.com"))

    with _transport(handler):
        netapi_collector._fetch("compromised-check", {"value": "example.com"})
    assert "Authorization" not in seen[0].headers


def test_fetch_stops_reading_an_oversized_answer() -> None:
    chunk = b" " * 100_000
    sent: list[int] = []

    def chunks() -> Any:
        for i in range(1000):
            sent.append(i)
            yield chunk

    with (
        _transport(lambda _request: httpx.Response(200, content=chunks())),
        patch.object(netapi_collector._logger, "warning") as warning,
    ):
        assert netapi_collector._fetch("lookup-ip", {"ip": "8.8.4.4"}, "test-key") is None
    warning.assert_called_once_with("netapi_collector_response_too_large", method="lookup-ip")
    assert len(sent) * len(chunk) <= netapi_collector.MAX_RESPONSE_BYTES + 2 * len(chunk)


def test_fetch_does_not_follow_redirects() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://example.net/"})

    with _transport(handler):
        assert netapi_collector._fetch("lookup-ip", {"ip": "8.8.4.4"}, "test-key") is None
    assert seen == ["netapi.com"]


@pytest.mark.parametrize("status", [400, 401, 403, 429, 500])
def test_logs_carry_no_provider_text_key_or_seed(status: int) -> None:
    body = {"error": {"code": "PROVIDER-CODE", "message": "PROVIDER-TEXT"}}
    with (
        _transport(lambda _request: httpx.Response(status, json=body)),
        patch.object(netapi_collector, "_logger") as logger,
    ):
        assert netapi_collector._fetch("lookup-ip", {"ip": "8.8.4.4"}, "secret-key") is None

    assert logger.method_calls
    logged = str(logger.method_calls)
    assert str(status) in logged
    for text in ("PROVIDER", "secret-key", "8.8.4.4"):
        assert text not in logged


def test_mismatch_log_carries_no_provider_text_or_seed(enabled: None) -> None:
    answer = _listed_domain("PROVIDER-TEXT", block_reason="PROVIDER-TEXT")
    with patch.object(netapi_collector, "_logger") as logger:
        _collect({"compromised-check": answer}, "DomainName", "example.com")
    assert logger.warning.called
    logged = str(logger.method_calls)
    assert "PROVIDER-TEXT" not in logged
    assert "example.com" not in logged


@pytest.mark.parametrize(
    "content",
    [b"", b"no json", b"\xff\xfe", b"[" * 200_000, json.dumps(["unexpected"]).encode()],
    ids=["empty", "text", "not utf-8", "nested too deeply", "not an object"],
)
def test_fetch_handles_a_bad_body(content: bytes) -> None:
    with _transport(lambda _request: httpx.Response(200, content=content)):
        assert netapi_collector._fetch("compromised-check", {"value": "example.com"}) is None


# ---------------------------------------------------------------------------
# Executor persistence
# ---------------------------------------------------------------------------


def test_executor_persists_reverse_ip_and_listings(tmp_path: Any, keyed: None) -> None:
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    fetch = _fake_fetch({"compromised-check": _listed_ip(), "lookup-ip": _lookup_ip()})
    with patch.object(netapi_collector, "_fetch", fetch):
        result = run_osint_collection(
            "IPv4Address", "8.8.4.4", kg=kg, collector_names=["netapi_collector"]
        )

    assert result.error_count == 0, result.errors
    edges = {(p.from_value, p.edge_type, p.to_value) for p in result.persisted}
    assert edges == {
        ("8.8.4.4", "listed_in", "netapi-compromised-ips"),
        ("8.8.4.4", "hosts", "example.net"),
        ("8.8.4.4", "hosts", "example.org"),
        ("example.org", "listed_in", "netapi-compromised-domains"),
        ("8.8.4.4", "part_of_as", "15169"),
    }
    assert kg.get_node("Blocklist", "netapi-compromised-ips") is not None
    assert kg.get_node("Blocklist", "netapi-compromised-domains") is not None


def test_executor_persists_domain_lookup(tmp_path: Any, keyed: None) -> None:
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    fetch = _fake_fetch({"compromised-check": _listed_domain(), "lookup-domain": _lookup_domain()})
    with patch.object(netapi_collector, "_fetch", fetch):
        result = run_osint_collection(
            "DomainName", "example.com", kg=kg, collector_names=["netapi_collector"]
        )

    assert result.error_count == 0, result.errors
    edges = {(p.from_value, p.edge_type, p.to_value) for p in result.persisted}
    assert edges == {
        ("example.com", "listed_in", "netapi-compromised-domains"),
        ("example.com", "resolves_to", "140.82.121.3"),
        ("example.com", "ns_for", "a.iana-servers.net"),
        ("example.com", "ns_for", "b.iana-servers.net"),
        ("140.82.121.3", "part_of_as", "36459"),
    }
