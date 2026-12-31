# ruff: noqa: S101
"""Nano integration through the registered collector, HTTP and both graph stores."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from zettelforge.graph_retriever import GraphSource, StoreGraphSource
from zettelforge.knowledge_graph import KnowledgeGraph
from zettelforge.osint.executor import run_osint_collection
from zettelforge.sqlite_backend import SQLiteBackend

_WALLET = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"
_LEGACY = "xrb_" + _WALLET[5:]
_OTHER = "nano_1111111111111111111111111111111111111111111111111111hifc8npp"
_SEND = {
    "type": "send",
    "account": _OTHER,
    "amount": str(10**30 + 1),
    "height": "42",
    "local_timestamp": "1700000000",
    "confirmed": "true",
    "hash": "AB" * 32,
}
_RECEIVE = {**_SEND, "type": "receive", "amount": "1", "height": "41", "hash": "CD" * 32}
_Graph = tuple[dict[str, Any], GraphSource]


@pytest.fixture(params=["jsonl", "sqlite"])
def graph(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[_Graph]:
    options = {"collector_names": ["wallet_collector"]}
    if request.param == "jsonl":
        kg = KnowledgeGraph(data_dir=str(tmp_path))
        yield {**options, "kg": kg}, kg
    else:
        store = SQLiteBackend(data_dir=tmp_path)
        store.initialize()
        try:
            yield {**options, "store": store}, StoreGraphSource(store)
        finally:
            store.close()


def _rpc(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, object], status: int = 200
) -> list[httpx.Request]:
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            status,
            headers={"Content-Type": "application/json"},
            stream=httpx.ByteStream(json.dumps(body).encode()),
        )

    client = partial(httpx.Client, transport=httpx.MockTransport(respond))
    monkeypatch.setattr(httpx, "Client", client)
    monkeypatch.setenv("ZETTELFORGE_NANO_PROVIDER", "nano.to")
    return requests


def test_nano_retry_preserves_identity_and_provenance(
    graph: _Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    options, source = graph
    pending = {**_SEND, "confirmed": "false", "height": "43", "hash": "EF" * 32}
    requests = _rpc(monkeypatch, {"account": _WALLET, "history": [pending, _SEND, _RECEIVE]})
    first = run_osint_collection("CryptoWallet", _LEGACY, **options)
    retry = run_osint_collection("CryptoWallet", _WALLET, **options)

    assert first.error_count == retry.error_count == 0
    assert first.canonical_input_value == retry.canonical_input_value == _WALLET
    assert first.persisted_count == retry.persisted_count == 2
    assert first.persisted == retry.persisted
    assert len(requests) == 2
    for request in requests:
        assert request.method == "POST"
        assert str(request.url) == "https://rpc.nano.to"
        payload = json.loads(request.content)
        assert payload["account"] == _WALLET
        assert payload["action"] == "account_history"

    wallet = source.get_node("CryptoWallet", _WALLET)
    assert wallet is not None
    assert first.seed_node_id == retry.seed_node_id == wallet["node_id"]
    assert source.get_node("CryptoWallet", _LEGACY) is None
    assert source.get_node("Transaction", pending["hash"].lower()) is None
    edges = source.get_outgoing_edges(wallet["node_id"])
    assert len(edges) == 2
    expected = {
        "sent_transaction": (_SEND, _WALLET, _OTHER, "1.000000000000000000000000000001"),
        "received_transaction": (_RECEIVE, _OTHER, _WALLET, "0.000000000000000000000000000001"),
    }
    assert {edge["relationship"] for edge in edges} == set(expected)
    for edge in edges:
        row, sender, recipient, xno = expected[edge["relationship"]]
        node = source.get_node("Transaction", row["hash"].lower())
        assert node is not None
        assert edge["to_node_id"] == node["node_id"]
        props = node["properties"]
        assert props["chain"] == "nano"
        assert props["from_address"] == sender
        assert props["to_address"] == recipient
        assert props["value"] == row["amount"]
        assert props["value_xno"] == xno
        assert edge["properties"]["collector"] == "wallet_collector"
        for metadata in (props, edge["properties"]):
            assert metadata["provider"] == "rpc.nano.to"
            assert metadata["confirmed"] is True


@pytest.mark.parametrize(
    ("wallet", "changes"),
    [
        pytest.param(_WALLET, {"amount": "9"}, id="amount"),
        pytest.param(_WALLET, {"height": "43"}, id="height"),
        pytest.param(_WALLET, {"hash": "EF" * 32, "amount": "9"}, id="reused-height"),
        pytest.param(_WALLET, {"type": "receive"}, id="direction"),
        pytest.param(_WALLET, {"account": _WALLET}, id="counterparty"),
        # A receive on the other account has the same endpoints but needs its own hash.
        pytest.param(_OTHER, {"type": "receive", "account": _WALLET}, id="block-owner"),
    ],
)
def test_nano_conflicting_retry_rejects_whole_page(
    graph: _Graph, monkeypatch: pytest.MonkeyPatch, wallet: str, changes: dict[str, str]
) -> None:
    options, source = graph
    body: dict[str, object] = {"account": _WALLET, "history": [_SEND]}
    _rpc(monkeypatch, body)
    first = run_osint_collection("CryptoWallet", _WALLET, **options)
    assert first.persisted_count == 1
    assert first.seed_node_id is not None
    tx_hash = _SEND["hash"].lower()
    original = deepcopy(source.get_node("Transaction", tx_hash))
    edges = deepcopy(source.get_outgoing_edges(first.seed_node_id))

    body.update(account=wallet, history=[_RECEIVE, {**_SEND, **changes}])
    retry = run_osint_collection("CryptoWallet", wallet, **options)

    assert retry.error_count == 1
    assert retry.errors[0].message == "Conflicting stored Nano transaction"
    assert retry.persisted_count == 0
    assert source.get_node("Transaction", _RECEIVE["hash"].lower()) is None
    assert source.get_node("Transaction", "ef" * 32) is None
    assert source.get_node("Transaction", tx_hash) == original
    assert source.get_outgoing_edges(first.seed_node_id) == edges
    if wallet != _WALLET:
        assert retry.seed_node_id is not None
        assert source.get_outgoing_edges(retry.seed_node_id) == []


def test_nano_retry_preserves_annotations_and_first_timestamp(
    graph: _Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    options, source = graph
    body: dict[str, object] = {"account": _WALLET, "history": [_SEND]}
    _rpc(monkeypatch, body)
    first = run_osint_collection("CryptoWallet", _WALLET, **options)
    assert first.persisted_count == 1
    tx_hash = _SEND["hash"].lower()
    node = source.get_node("Transaction", tx_hash)
    assert node is not None
    annotated = {**node["properties"], "analyst_note": "Reviewed"}
    if "kg" in options:
        options["kg"].add_node("Transaction", tx_hash, annotated)
    else:
        options["store"].add_kg_node("Transaction", tx_hash, annotated)

    for timestamp in ("0", "1700000001"):
        body["history"] = [{**_SEND, "local_timestamp": timestamp}]
        retry = run_osint_collection("CryptoWallet", _LEGACY, **options)
        assert retry.error_count == 0
        assert retry.persisted == first.persisted
        node = source.get_node("Transaction", tx_hash)
        assert node is not None
        assert node["properties"] == annotated


def test_nano_dry_run_validates_without_writes(
    graph: _Graph, monkeypatch: pytest.MonkeyPatch
) -> None:
    options, source = graph
    requests = _rpc(monkeypatch, {"account": _WALLET, "history": [_SEND]})
    result = run_osint_collection("CryptoWallet", _WALLET, persist=False, **options)

    assert len(requests) == result.tuples_collected == 1
    assert result.error_count == result.persisted_count == 0
    assert result.seed_node_id is None
    assert source.get_node("CryptoWallet", _WALLET) is None
    assert source.get_node("Transaction", _SEND["hash"].lower()) is None


@pytest.mark.parametrize(
    ("status", "body", "errors"),
    [
        pytest.param(200, {"account": _WALLET, "history": []}, 0, id="empty-list"),
        pytest.param(200, {"account": _WALLET, "history": ""}, 0, id="empty-string"),
        pytest.param(503, {"error": "private detail"}, 1, id="http-error"),
        pytest.param(200, {"error": "private detail"}, 1, id="rpc-error"),
        pytest.param(200, {"account": _OTHER, "history": [_SEND]}, 1, id="wrong-account"),
        pytest.param(
            200,
            {"account": _WALLET, "history": [_SEND, {**_RECEIVE, "amount": "private detail"}]},
            1,
            id="malformed-second-row",
        ),
    ],
)
def test_nano_empty_and_failed_lookups_write_no_transactions(
    graph: _Graph,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status: int,
    body: dict[str, object],
    errors: int,
) -> None:
    options, source = graph
    requests = _rpc(monkeypatch, body, status)
    result = run_osint_collection("CryptoWallet", _WALLET, **options)

    assert len(requests) == 1
    assert result.error_count == errors
    assert _WALLET not in caplog.text
    assert "private detail" not in caplog.text
    for error in result.errors:
        assert error.collector_name == "wallet_collector"
        assert "private detail" not in error.message
        assert _WALLET not in error.message
    assert result.tuples_collected == result.persisted_count == 0
    assert result.seed_node_id is not None
    assert source.get_outgoing_edges(result.seed_node_id) == []
    for row in (_SEND, _RECEIVE):
        assert source.get_node("Transaction", row["hash"].lower()) is None


@pytest.mark.parametrize("provider", [None, "unknown"])
def test_nano_requires_explicit_provider(
    graph: _Graph, monkeypatch: pytest.MonkeyPatch, provider: str | None
) -> None:
    options, source = graph
    requests = _rpc(monkeypatch, {"account": _WALLET, "history": [_SEND]})
    if provider is None:
        monkeypatch.delenv("ZETTELFORGE_NANO_PROVIDER")
    else:
        monkeypatch.setenv("ZETTELFORGE_NANO_PROVIDER", provider)
    result = run_osint_collection("CryptoWallet", _WALLET, **options)

    assert requests == []
    assert result.error_count == 1
    assert _WALLET not in result.errors[0].message
    assert result.tuples_collected == result.persisted_count == 0
    assert source.get_node("Transaction", _SEND["hash"].lower()) is None
