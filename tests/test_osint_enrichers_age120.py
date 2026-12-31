"""
AGE-120 live-enricher tests: whois email, reverse DNS, maigret, HIBP, wallet.

Fully mocked — no network, no disk beyond a tmp KG. Each collector is driven
through its single network seam so the pure mapping logic is exercised while
the live backend is never contacted. Also covers the new seed types in the
executor and the new ontology entities/edges.
"""

from __future__ import annotations

import builtins
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest

from zettelforge.graph_retriever import StoreGraphSource
from zettelforge.knowledge_graph import KnowledgeGraph
from zettelforge.ontology import ENTITY_TYPES, OntologyValidator
from zettelforge.osint.collectors.breach import hibp_collector
from zettelforge.osint.collectors.financial import wallet_collector
from zettelforge.osint.collectors.infrastructure import dns_collector, whois_collector
from zettelforge.osint.collectors.people import maigret_collector
from zettelforge.osint.entity_resolver import canonicalise_value
from zettelforge.osint.executor import SUPPORTED_SEED_TYPES, run_osint_collection

# ---------------------------------------------------------------------------
# Ontology additions
# ---------------------------------------------------------------------------


def test_breach_entity_registered() -> None:
    assert "Breach" in ENTITY_TYPES


@pytest.mark.parametrize(
    ("from_type", "edge", "to_type"),
    [
        ("DomainName", "registered_by", "EmailAddress"),
        ("EmailAddress", "appeared_in_breach", "Breach"),
        ("Alias", "has_account", "SocialAccount"),
        ("CryptoWallet", "sent_transaction", "Transaction"),
        ("CryptoWallet", "received_transaction", "Transaction"),
    ],
)
def test_new_edges_validate(from_type: str, edge: str, to_type: str) -> None:
    ok, errs = OntologyValidator().validate_relation(from_type, edge, to_type)
    assert ok, f"{from_type} -{edge}-> {to_type} rejected: {errs}"


def test_appeared_in_breach_rejects_wrong_source() -> None:
    ok, _ = OntologyValidator().validate_relation("DomainName", "appeared_in_breach", "Breach")
    assert not ok


# ---------------------------------------------------------------------------
# entity_resolver canonicalization for the new seed / output types
# ---------------------------------------------------------------------------


def test_canonicalise_value_new_types() -> None:
    assert canonicalise_value("EmailAddress", " Alice@Example.COM ") == "alice@example.com"
    assert canonicalise_value("Alias", " BobZ ") == "bobz"
    assert (
        canonicalise_value("CryptoWallet", "0xABCdef0000000000000000000000000000000001")
        == "0xabcdef0000000000000000000000000000000001"
    )
    assert canonicalise_value("Transaction", " 0xDEADBEEF ") == "0xdeadbeef"
    assert canonicalise_value("SocialAccount", "AliceB@Twitter") == "aliceb@twitter"
    assert canonicalise_value("Breach", " Adobe ") == "adobe"


def test_new_seed_types_supported() -> None:
    for seed in ("EmailAddress", "Alias", "CryptoWallet"):
        assert seed in SUPPORTED_SEED_TYPES


# ---------------------------------------------------------------------------
# whois — registrant EmailAddress branch
# ---------------------------------------------------------------------------


def test_whois_domain_emits_registrant_email() -> None:
    fake = SimpleNamespace(
        org="Evil Corp",
        organization=None,
        registrant=None,
        name=None,
        emails=["Abuse@Evil.example"],
    )
    with patch.object(whois_collector, "_lookup_domain", return_value=fake):
        out = whois_collector.collect("DomainName", "evil.example")

    emails = [t for t in out if t.output_entity_type == "EmailAddress"]
    assert len(emails) == 1
    tup = emails[0]
    assert tup.edge_type == "registered_by"
    assert tup.from_entity_type == "DomainName"
    assert tup.output_value == "abuse@evil.example"  # canonicalized


def test_whois_domain_no_email_field_emits_only_org() -> None:
    fake = SimpleNamespace(org="Evil Corp", organization=None, registrant=None, name=None)
    with patch.object(whois_collector, "_lookup_domain", return_value=fake):
        out = whois_collector.collect("DomainName", "evil.example")
    assert {t.output_entity_type for t in out} == {"Organization"}


# ---------------------------------------------------------------------------
# DNS — reverse PTR for IP seeds
# ---------------------------------------------------------------------------


def test_dns_reverse_ptr_emits_hosts_domain() -> None:
    resolver = MagicMock()
    resolver.resolve.return_value = ["dns.google."]
    with (
        patch.object(dns_collector, "_make_resolver", return_value=resolver),
        patch.object(dns_collector, "_reverse_pointer", return_value="8.8.8.8.in-addr.arpa"),
    ):
        out = dns_collector.collect("IPv4Address", "8.8.8.8")

    assert len(out) == 1
    tup = out[0]
    assert tup.output_entity_type == "DomainName"
    assert tup.edge_type == "hosts"
    assert tup.from_entity_type == "IPv4Address"
    assert tup.output_value == "dns.google"


def test_dns_reverse_ptr_skips_non_global_ip() -> None:
    # Reserved/private IPs are skipped before any resolver is built.
    with patch.object(dns_collector, "_make_resolver", side_effect=AssertionError):
        assert dns_collector.collect("IPv4Address", "192.0.2.1") == []
        assert dns_collector.collect("IPv4Address", "10.0.0.1") == []


# ---------------------------------------------------------------------------
# maigret — username -> SocialAccount
# ---------------------------------------------------------------------------


def test_maigret_emits_social_accounts() -> None:
    rows = [
        {"platform": "GitHub", "url": "https://github.com/bobz"},
        {"platform": "Twitter", "url": "https://twitter.com/bobz"},
    ]
    out = maigret_collector._rows_to_tuples("bobz", rows)

    assert {t.output_entity_type for t in out} == {"SocialAccount"}
    assert all(t.edge_type == "has_account" for t in out)
    assert all(t.from_entity_type == "Alias" for t in out)
    ids = {t.output_value for t in out}
    assert ids == {"bobz@github", "bobz@twitter"}


def test_maigret_rejects_non_alias() -> None:
    assert maigret_collector.collect("EmailAddress", "x@y.com") == []


def test_maigret_disabled_without_importing_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """A leftover Maigret installation must not reactivate vulnerable parsing."""
    real_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name == "maigret" or name.startswith("maigret."):
            pytest.fail("Disabled collector imported the vulnerable backend")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    with patch.object(maigret_collector._logger, "warning") as warning:
        assert maigret_collector.collect("Alias", "BobZ") == []
    warning.assert_called_once_with("maigret_collector_disabled", advisory="CVE-2026-126190")


# ---------------------------------------------------------------------------
# HIBP — email -> Breach
# ---------------------------------------------------------------------------


def test_hibp_emits_breaches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIBP_API_KEY", "test-key")
    breaches = [
        {
            "Name": "Adobe",
            "Title": "Adobe",
            "Domain": "adobe.com",
            "PwnCount": 153000000,
            "DataClasses": ["Email addresses", "Passwords"],
            "IsVerified": True,
        },
        {"Name": "LinkedIn", "Domain": "linkedin.com"},
    ]
    with patch.object(hibp_collector, "_fetch_breaches", return_value=breaches) as fetch:
        out = hibp_collector.collect("EmailAddress", "Victim@Example.com")
        # key passed to the seam, email canonicalized
        fetch.assert_called_once()
        assert fetch.call_args.args[0] == "victim@example.com"
        assert fetch.call_args.args[1] == "test-key"

    assert {t.output_entity_type for t in out} == {"Breach"}
    assert all(t.edge_type == "appeared_in_breach" for t in out)
    assert {t.output_value for t in out} == {"Adobe", "LinkedIn"}


def test_hibp_fail_closed_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HIBP_API_KEY", raising=False)
    assert hibp_collector.collect("EmailAddress", "x@y.com") == []


def test_hibp_logs_redacted_email_reference() -> None:
    class FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"unexpected": "shape"}

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def get(self, *args, **kwargs):
            return FakeResponse()

    with (
        patch.object(hibp_collector.httpx, "Client", FakeClient),
        patch.object(hibp_collector._logger, "warning") as warning,
    ):
        assert hibp_collector._fetch_breaches("victim@example.com", "test-key") == []

    assert warning.call_args.args == ("hibp_collector_unexpected_shape",)
    assert "email" not in warning.call_args.kwargs
    assert warning.call_args.kwargs["email_ref"] == hibp_collector._email_log_ref(
        "victim@example.com"
    )
    assert "victim@example.com" not in str(warning.call_args)


# ---------------------------------------------------------------------------
# Wallet — CryptoWallet -> Transaction
# ---------------------------------------------------------------------------


def _wallet() -> str:
    return "0x" + "ab" * 20  # 40 hex chars


def test_wallet_emits_sent_and_received(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ETHERSCAN_API_KEY", "test-key")
    wallet = _wallet()
    other = "0x" + "cd" * 20
    txs = [
        {"hash": "0xAAA", "from": wallet, "to": other, "value": "10", "blockNumber": "1"},
        {"hash": "0xBBB", "from": other, "to": wallet, "value": "20", "blockNumber": "2"},
    ]
    with patch.object(wallet_collector, "_fetch_transactions", return_value=txs):
        out = wallet_collector.collect("CryptoWallet", wallet.upper())  # checksummed input

    by_edge = {t.edge_type for t in out}
    assert by_edge == {"sent_transaction", "received_transaction"}
    assert all(t.output_entity_type == "Transaction" for t in out)
    sent = next(t for t in out if t.edge_type == "sent_transaction")
    assert sent.from_entity_type == "CryptoWallet"
    assert sent.to_entity_type == "Transaction"
    assert sent.output_value == "0xaaa"
    received = next(t for t in out if t.edge_type == "received_transaction")
    assert received.from_entity_type == "CryptoWallet"
    assert received.to_entity_type == "Transaction"
    assert received.output_value == "0xbbb"


def test_wallet_fetch_uses_etherscan_v2_chainid() -> None:
    calls: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"result": []}

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def get(self, url: str, *, params: dict[str, str]):
            calls["url"] = url
            calls["params"] = params
            return FakeResponse()

    with patch.object(wallet_collector.httpx, "Client", FakeClient):
        assert wallet_collector._fetch_transactions(_wallet(), "test-key") == []

    assert calls["url"] == "https://api.etherscan.io/v2/api"
    params = calls["params"]
    assert isinstance(params, dict)
    assert params["chainid"] == "1"
    assert params["apikey"] == "test-key"


def test_wallet_http_error_log_does_not_leak_api_key() -> None:
    class RaisingClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return None

        def get(self, url: str, *, params: dict[str, str]):
            request = httpx.Request("GET", f"{url}?apikey={params['apikey']}")
            raise httpx.RequestError("request failed with test-key", request=request)

    with (
        patch.object(wallet_collector.httpx, "Client", RaisingClient),
        patch.object(wallet_collector._logger, "warning") as warning,
    ):
        assert wallet_collector._fetch_transactions(_wallet(), "test-key") == []

    assert warning.call_args.args == ("wallet_collector_http_error",)
    assert "test-key" not in str(warning.call_args)


def test_wallet_rejects_non_evm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ETHERSCAN_API_KEY", "test-key")
    assert wallet_collector.collect("CryptoWallet", "1BoatSLRHtKNngkdXEeobR76b53LETtpyT") == []


def test_wallet_fail_closed_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    assert wallet_collector.collect("CryptoWallet", _wallet()) == []


# ---------------------------------------------------------------------------
# Executor end-to-end: a new seed type persists through the full path
# ---------------------------------------------------------------------------


def test_executor_persists_wallet_transactions(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ETHERSCAN_API_KEY", "test-key")
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    wallet = _wallet()
    txs = [{"hash": "0xAAA", "from": wallet, "to": "0x" + "cd" * 20, "value": "1"}]

    with patch.object(wallet_collector, "_fetch_transactions", return_value=txs):
        result = run_osint_collection(
            "CryptoWallet",
            wallet,
            kg=kg,
            collector_names=["wallet_collector"],
        )

    assert result.error_count == 0
    assert result.persisted_count == 1
    persisted = result.persisted[0]
    assert persisted.edge_type == "sent_transaction"
    assert kg.get_node("Transaction", "0xaaa") is not None
    assert kg.get_node("CryptoWallet", wallet) is not None


def test_executor_persists_osint_to_scoped_store(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from zettelforge.sqlite_backend import SQLiteBackend

    monkeypatch.setenv("ETHERSCAN_API_KEY", "test-key")
    store = SQLiteBackend(data_dir=tmp_path)
    store.initialize()
    wallet = _wallet()
    other = "0x" + "cd" * 20
    txs = [
        {"hash": "0xAAA", "from": wallet, "to": other, "value": "1"},
        {"hash": "0xBBB", "from": other, "to": wallet, "value": "2"},
    ]

    try:
        with patch.object(wallet_collector, "_fetch_transactions", return_value=txs):
            result = run_osint_collection(
                "CryptoWallet",
                wallet,
                store=store,
                collector_names=["wallet_collector"],
            )

        assert result.error_count == 0
        assert result.persisted_count == 2
        source = StoreGraphSource(store)
        wallet_node = source.get_node("CryptoWallet", wallet)
        assert wallet_node is not None
        outgoing = source.get_outgoing_edges(wallet_node["node_id"])
        assert {edge["relationship"] for edge in outgoing} == {
            "sent_transaction",
            "received_transaction",
        }
        targets = {source.get_node_by_id(edge["to_node_id"])["entity_value"] for edge in outgoing}
        assert targets == {"0xaaa", "0xbbb"}
    finally:
        store.close()


def test_executor_accepts_email_seed_without_keys(tmp_path) -> None:
    # No API keys set: every EmailAddress collector fails closed, but the seed
    # still validates and persists and the run does not raise.
    kg = KnowledgeGraph(data_dir=str(tmp_path))
    result = run_osint_collection("EmailAddress", "Person@Example.com", kg=kg)
    assert result.canonical_input_value == "person@example.com"
    assert result.seed_node_id is not None


# ---------------------------------------------------------------------------
# Wallet — Nano (XNO) accounts through the keyless node RPC
# ---------------------------------------------------------------------------

# Nano's public genesis account and its well-known burn address.
_NANO_GENESIS = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"
_NANO_BURN = "nano_1111111111111111111111111111111111111111111111111111hifc8npp"


def test_nano_address_checksum() -> None:
    from zettelforge.osint.ontology import is_nano_address

    assert is_nano_address(_NANO_GENESIS)
    assert is_nano_address(_NANO_BURN)
    assert is_nano_address("xrb_" + _NANO_GENESIS[5:])
    assert not is_nano_address(_NANO_GENESIS[:-1] + "4")
    assert not is_nano_address(_NANO_GENESIS.upper())
    assert not is_nano_address(_wallet())


def _nano_record(**changes):
    return {
        "type": "send",
        "account": _NANO_BURN,
        "amount": "1" + "0" * 30,
        "local_timestamp": "1700000000",
        "height": "42",
        "hash": "AB" * 32,
        "confirmed": "true",
        **changes,
    }


@pytest.fixture
def nano_rpc(monkeypatch: pytest.MonkeyPatch):
    """Exercise the real request and validation paths without contacting a provider."""
    monkeypatch.setenv("ZETTELFORGE_NANO_PROVIDER", "nano.to")
    monkeypatch.setenv("ETHERSCAN_API_KEY", "test-etherscan-key")
    client = httpx.Client
    calls = []

    def install(body=None, *, status=200, content=None, headers=None):
        def respond(request):
            calls.append(request)
            if isinstance(body, Exception):
                raise body
            if content is not None:
                return httpx.Response(status, content=content, headers=headers)
            return httpx.Response(status, json=body, headers=headers)

        def make_client(**kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False
            return client(transport=httpx.MockTransport(respond), **kwargs)

        monkeypatch.setattr(httpx, "Client", make_client)
        return calls

    return install


def test_nano_fetch_calls_account_history(nano_rpc, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    monkeypatch.delenv("ETHERSCAN_API_KEY")
    history = [
        _nano_record(account="xrb_" + _NANO_BURN[5:]),
        _nano_record(hash="ab" * 32),
        _nano_record(type="receive", amount="5", height="41", hash="CD" * 32, local_timestamp="0"),
        _nano_record(confirmed="false", hash="EF" * 32, height="40"),
    ]
    calls = nano_rpc({"account": _NANO_GENESIS, "history": history})
    sent, received = wallet_collector.collect("CryptoWallet", "  xrb_" + _NANO_GENESIS[5:] + " ")
    (request,) = calls
    assert request.method == "POST" and str(request.url) == "https://rpc.nano.to"
    assert json.loads(request.content) == {
        "action": "account_history",
        "account": _NANO_GENESIS,
        "count": "100",
    }
    assert sent.edge_type == "sent_transaction"
    assert sent.output_value == "ab" * 32
    assert sent.output_props == {
        "tx_hash": sent.output_value,
        "chain": "nano",
        "from_address": _NANO_GENESIS,
        "to_address": _NANO_BURN,
        "value": "1" + "0" * 30,
        "value_xno": "1",
        "timestamp": "1700000000",
        "block": "42",
        "confirmed": True,
        "provider": "rpc.nano.to",
    }
    assert received.edge_type == "received_transaction"
    assert received.output_props["from_address"] == _NANO_BURN
    assert received.output_props["to_address"] == _NANO_GENESIS
    assert "timestamp" not in received.output_props
    assert received.output_props["value_xno"] == "0." + "0" * 29 + "5"


@pytest.mark.parametrize("provider", [None, "", "true", "https://example.invalid", "nano.to.evil"])
def test_nano_requires_explicit_selection(provider, nano_rpc, monkeypatch) -> None:
    if provider is None:
        monkeypatch.delenv("ZETTELFORGE_NANO_PROVIDER")
    else:
        monkeypatch.setenv("ZETTELFORGE_NANO_PROVIDER", provider)
    calls = nano_rpc()
    with pytest.raises(wallet_collector.NanoCollectionError, match="ZETTELFORGE_NANO_PROVIDER"):
        wallet_collector.collect("CryptoWallet", _NANO_GENESIS)
    assert not calls


def test_nano_pending_only_is_empty(nano_rpc) -> None:
    nano_rpc({"account": _NANO_GENESIS, "history": [_nano_record(confirmed=False)]})
    assert wallet_collector.collect("CryptoWallet", _NANO_GENESIS) == []


def test_nano_invalid_checksum_is_not_looked_up(nano_rpc) -> None:
    calls = nano_rpc()
    for invalid in (_NANO_GENESIS[:-1] + "4", _NANO_GENESIS.upper(), "nano_" + "0" * 60):
        assert wallet_collector.collect("CryptoWallet", invalid) == []
    assert not calls


@pytest.mark.parametrize("history", ["", []])
def test_nano_fetch_empty_account(nano_rpc, history) -> None:
    calls = nano_rpc({"account": _NANO_BURN, "history": history})
    assert wallet_collector.collect("CryptoWallet", _NANO_BURN) == []
    (request,) = calls
    assert b"test-etherscan-key" not in request.content
    assert b"test-etherscan-key" not in bytes(request.url.raw_path)
    assert "test-etherscan-key" not in str(request.headers)


@pytest.mark.parametrize(
    ("raw", "display"),
    [
        ("1", "0." + "0" * 29 + "1"),
        ("15" + "0" * 29, "1.5"),
        (str(2**128 - 1), "340282366.920938463463374607431768211455"),
    ],
)
def test_nano_exact_raw_and_display_units(nano_rpc, raw, display) -> None:
    nano_rpc({"account": _NANO_GENESIS, "history": [_nano_record(amount=raw, confirmed=True)]})
    (tx,) = wallet_collector.collect("CryptoWallet", _NANO_GENESIS)
    assert tx.output_props["value"] == raw
    assert tx.output_props["value_xno"] == display


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"account": _NANO_BURN, "history": [_nano_record()]},
        {"history": []},
        {"account": _NANO_GENESIS},
        {"error": "private provider diagnostic"},
        {"account": _NANO_GENESIS, "error": "private provider diagnostic", "history": []},
        {"account": _NANO_GENESIS, "history": [_nano_record()] * 101},
        {"account": _NANO_GENESIS, "history": [_nano_record(), "invalid"]},
        {"account": _NANO_GENESIS, "history": [_nano_record(), _nano_record(amount="6")]},
        {"account": _NANO_GENESIS, "history": [_nano_record(), _nano_record(hash="CD" * 32)]},
        {"account": _NANO_GENESIS, "history": [_nano_record(), _nano_record(confirmed=False)]},
        {"account": _NANO_GENESIS, "history": [_nano_record(confirmed="false"), _nano_record()]},
        {
            "account": _NANO_GENESIS,
            "history": [{k: v for k, v in _nano_record().items() if k != "confirmed"}],
        },
    ],
)
def test_nano_rejects_inconsistent_page(nano_rpc, body) -> None:
    calls = nano_rpc(body)
    with pytest.raises(wallet_collector.NanoCollectionError) as caught:
        wallet_collector.collect("CryptoWallet", _NANO_GENESIS)
    assert "private provider diagnostic" not in str(caught.value)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        {"amount": "0"},
        {"hash": "0" * 64},
        {"amount": -1},
        {"amount": "3.25"},
        {"amount": "02"},
        {"amount": "1e3"},
        {"amount": str(2**128)},
        {"amount": "1" * 6000},
        {"height": "0"},
        {"height": str(2**64)},
        {"local_timestamp": "??"},
        {"account": _NANO_BURN[:-1] + "4"},
        {"account": None},
        {"type": "change"},
        {"hash": "AB"},
        {"hash": "gg" * 32},
        {"hash": None},
        {"confirmed": 1},
        {"confirmed": "yes"},
        {"confirmed": None},
    ],
)
def test_nano_rejects_bad_records_atomically(nano_rpc, invalid) -> None:
    rows = [_nano_record(hash="CD" * 32, height="43"), _nano_record(**invalid)]
    nano_rpc({"account": _NANO_GENESIS, "history": rows})
    with pytest.raises(wallet_collector.NanoCollectionError):
        wallet_collector.collect("CryptoWallet", _NANO_GENESIS)


@pytest.mark.parametrize(
    "response",
    [
        {"status": 302, "headers": {"Location": "https://example.invalid"}},
        {"status": 503},
        {"status": 429},
        {"content": b"bad json"},
        {"content": b'{"account":"' + _NANO_GENESIS.encode() + b'","history":"bad","history":[]}'},
        {"content": b"{}", "headers": {"Content-Encoding": "custom"}},
        {"content": b" " * (256 * 1024) + b"{}"},
        {"body": httpx.ReadTimeout("private provider diagnostic")},
    ],
)
def test_nano_provider_errors_are_safe_and_not_retried(nano_rpc, response) -> None:
    calls = nano_rpc(**response)
    with pytest.raises(wallet_collector.NanoCollectionError) as caught:
        wallet_collector.collect("CryptoWallet", _NANO_GENESIS)
    assert len(calls) == 1
    assert "private provider diagnostic" not in str(caught.value)
    assert _NANO_GENESIS not in str(caught.value)
