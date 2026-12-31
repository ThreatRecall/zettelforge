"""Collect sent and received transactions for CryptoWallet seeds.

EVM lookups require ETHERSCAN_API_KEY. Nano account_history requires explicit
provider selection because the external service learns the account of interest.
Nano failures are reported through the OSINT executor. No automatic retries.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from zettelforge.log import get_logger
from zettelforge.osint.ontology import canonicalize_tx_hash, canonicalize_wallet, is_nano_address
from zettelforge.osint.transform_registry import (
    TRANSFORM_REGISTRY,
    CollectorTuple,
    TransformMetadata,
)

_logger = get_logger("zettelforge.osint.collectors.wallet")

API_KEY_ENV = "ETHERSCAN_API_KEY"
API_URL = "https://api.etherscan.io/v2/api"
CHAIN = "eth"
CHAIN_ID = "1"
DEFAULT_TIMEOUT = 15.0
# Cap so a high-volume wallet cannot flood the graph in one collection.
MAX_TX = 100

# Nano (XNO): keyless public node RPC (https://docs.nano.org/commands/rpc-protocol/).
NANO_RPC_URL = "https://rpc.nano.to"
NANO_CHAIN = "nano"


def _fetch_transactions(wallet: str, api_key: str) -> list[dict[str, Any]]:
    """Call Etherscan V2 ``account/txlist``. Returns the parsed tx list.

    The API key travels only in the query string and is never logged. A
    ``status`` of ``"0"`` (no transactions or upstream error) yields ``[]``.
    """
    params = {
        "chainid": CHAIN_ID,
        "module": "account",
        "action": "txlist",
        "address": wallet,
        "startblock": "0",
        "endblock": "99999999",
        "page": "1",
        "offset": str(MAX_TX),
        "sort": "desc",
        "apikey": api_key,
    }
    try:
        with httpx.Client(timeout=DEFAULT_TIMEOUT) as client:
            response = client.get(API_URL, params=params)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        _logger.warning(
            "wallet_collector_http_error",
            wallet=wallet,
            error_type=exc.__class__.__name__,
            status_code=status_code,
        )
        return []
    except ValueError as exc:  # JSON decode error
        _logger.warning(
            "wallet_collector_json_error",
            wallet=wallet,
            error_type=exc.__class__.__name__,
        )
        return []
    if not isinstance(payload, dict):
        _logger.warning("wallet_collector_unexpected_shape", wallet=wallet)
        return []
    result = payload.get("result")
    if not isinstance(result, list):
        # status "0" with a string message (e.g. "No transactions found").
        _logger.debug("wallet_collector_no_result", wallet=wallet, status=payload.get("status"))
        return []
    return [tx for tx in result if isinstance(tx, dict)]


class NanoCollectionError(ValueError):
    """Safe to report through the executor without exposing the seed or upstream text."""


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise NanoCollectionError("Duplicate Nano response field")
    return result


def _fetch_nano_history(wallet: str) -> list[object]:
    """Fetch at most one page from the explicitly selected provider."""
    if os.environ.get("ZETTELFORGE_NANO_PROVIDER") != "nano.to":
        raise NanoCollectionError(
            "Nano lookup disabled. Set ZETTELFORGE_NANO_PROVIDER=nano.to to opt in."
        )
    request = {"action": "account_history", "account": wallet, "count": str(MAX_TX)}
    body = bytearray()
    try:
        with (
            httpx.Client(
                timeout=DEFAULT_TIMEOUT, trust_env=False, follow_redirects=False
            ) as client,
            client.stream(
                "POST", NANO_RPC_URL, json=request, headers={"Accept-Encoding": "identity"}
            ) as response,
        ):
            if response.status_code != 200:
                raise NanoCollectionError(f"Nano RPC HTTP {response.status_code}")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise NanoCollectionError("Unsupported Nano response encoding")
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > 256 * 1024:
                    raise NanoCollectionError("Nano response too large")
                body.extend(chunk)
    except httpx.HTTPError:
        raise NanoCollectionError("Nano RPC request failed") from None
    try:
        payload = json.loads(body, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise NanoCollectionError("Invalid Nano RPC response") from None
    if not isinstance(payload, dict) or "error" in payload:
        raise NanoCollectionError("Nano RPC returned an error")
    account = payload.get("account")
    if not isinstance(account, str) or canonicalize_wallet(account) != wallet:
        raise NanoCollectionError("Nano account mismatch")
    history = payload.get("history")
    if history == "":
        return []
    if not isinstance(history, list) or len(history) > MAX_TX:
        raise NanoCollectionError("Invalid Nano history")
    return history


def _decimal_field(value: object, bits: int, *, minimum: int = 1) -> str:
    """Require a canonical unsigned decimal string before any integer conversion."""
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"0|[1-9][0-9]{0,38}", value)
        or not minimum <= int(value) < (1 << bits)
    ):
        raise NanoCollectionError("Invalid Nano numeric field")
    return value


def _nano_block(wallet: str, record: object) -> CollectorTuple:
    """Use only fields validated here, including the provider's confirmation flag."""
    if not isinstance(record, dict):
        raise NanoCollectionError("Invalid Nano history entry")
    confirmed = record.get("confirmed")
    if not isinstance(confirmed, bool) and confirmed not in ("true", "false"):
        raise NanoCollectionError("Unknown Nano confirmation state")
    kind = record.get("type")
    raw_hash = record.get("hash")
    account = record.get("account")
    if (
        kind not in ("send", "receive")
        or not isinstance(raw_hash, str)
        or not re.fullmatch(r"[0-9A-Fa-f]{64}", raw_hash)
        or raw_hash == "0" * 64
        or not isinstance(account, str)
        or not is_nano_address(account)
    ):
        raise NanoCollectionError("Invalid Nano block")
    counterparty = canonicalize_wallet(account)
    sender, recipient = (wallet, counterparty) if kind == "send" else (counterparty, wallet)
    tx_hash = canonicalize_tx_hash(raw_hash)
    raw = _decimal_field(record.get("amount"), 128)
    # One XNO is 10**30 raw. Decimal placement preserves all 128 bits of precision.
    digits = raw.zfill(31)
    provenance = {"provider": "rpc.nano.to", "confirmed": confirmed is True or confirmed == "true"}
    props: dict[str, Any] = {
        **provenance,
        "tx_hash": tx_hash,
        "chain": NANO_CHAIN,
        "from_address": sender,
        "to_address": recipient,
        "value": raw,
        "value_xno": (digits[:-30] + "." + digits[-30:]).rstrip("0").rstrip("."),
        "block": _decimal_field(record.get("height"), 64),
    }
    timestamp = _decimal_field(record.get("local_timestamp", "0"), 64, minimum=0)
    if timestamp != "0":
        props["timestamp"] = timestamp
    return CollectorTuple(
        output_entity_type="Transaction",
        output_value=tx_hash,
        edge_type="sent_transaction" if kind == "send" else "received_transaction",
        from_entity_type="CryptoWallet",
        to_entity_type="Transaction",
        output_props=props,
        edge_props=provenance,
    )


def _nano_to_tuples(wallet: str, records: list[object]) -> list[CollectorTuple]:
    """Validate the whole page before exposing any transactions to the executor."""
    blocks: dict[str, CollectorTuple] = {}
    heights: dict[str, str] = {}
    for record in records:
        block = _nano_block(wallet, record)
        tx_hash = block.output_value
        height = block.output_props["block"]
        if (
            blocks.setdefault(tx_hash, block) != block
            or heights.setdefault(height, tx_hash) != tx_hash
        ):
            raise NanoCollectionError("Inconsistent Nano block history")
    return [block for block in blocks.values() if block.output_props["confirmed"]]


def _tx_props(record: dict[str, Any]) -> dict[str, Any] | None:
    """Map an Etherscan tx record to ``Transaction`` entity properties.

    Returns ``None`` if the record has no usable ``hash`` (the required field).
    """
    raw_hash = record.get("hash")
    if not isinstance(raw_hash, str) or not raw_hash.strip():
        return None
    props: dict[str, Any] = {"tx_hash": canonicalize_tx_hash(raw_hash), "chain": CHAIN}
    for src, dst in (
        ("from", "from_address"),
        ("to", "to_address"),
        ("value", "value"),
        ("timeStamp", "timestamp"),
        ("blockNumber", "block"),
    ):
        value = record.get(src)
        if isinstance(value, str) and value.strip():
            props[dst] = value.strip()
    return props


def _to_tuples(wallet: str, records: list[dict[str, Any]]) -> list[CollectorTuple]:
    """Map tx records to sent/received CollectorTuples for ``wallet``."""
    out: list[CollectorTuple] = []
    seen: set[tuple[str, str]] = set()
    for record in records[:MAX_TX]:
        props = _tx_props(record)
        if props is None:
            continue
        tx_hash = props["tx_hash"]
        sender = str(record.get("from", "")).strip().lower()
        recipient = str(record.get("to", "")).strip().lower()

        if sender == wallet and ("sent", tx_hash) not in seen:
            seen.add(("sent", tx_hash))
            out.append(
                CollectorTuple(
                    output_entity_type="Transaction",
                    output_value=tx_hash,
                    edge_type="sent_transaction",
                    from_entity_type="CryptoWallet",
                    to_entity_type="Transaction",
                    output_props=props,
                    edge_props={},
                )
            )
        if recipient == wallet and ("received", tx_hash) not in seen:
            seen.add(("received", tx_hash))
            out.append(
                CollectorTuple(
                    output_entity_type="Transaction",
                    output_value=tx_hash,
                    edge_type="received_transaction",
                    from_entity_type="CryptoWallet",
                    to_entity_type="Transaction",
                    output_props=props,
                    edge_props={},
                )
            )
    return out


def collect(input_entity_type: str, input_value: str) -> list[CollectorTuple]:
    """Enumerate transactions for a CryptoWallet. Respect provider opt-in."""
    if input_entity_type != "CryptoWallet":
        return []

    wallet = canonicalize_wallet(input_value)
    if is_nano_address(wallet):
        return _nano_to_tuples(wallet, _fetch_nano_history(wallet))

    # Otherwise EVM hex wallets only; other addresses are out of scope for this backend.
    if not wallet.startswith("0x"):
        _logger.debug("wallet_collector_non_evm")
        return []

    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        _logger.debug("wallet_collector_no_api_key", env=API_KEY_ENV)
        return []

    return _to_tuples(wallet, _fetch_transactions(wallet, api_key))


_METADATA = TransformMetadata(
    name="wallet_collector",
    description="Block explorer: enumerate a wallet's sent/received transactions.",
    input_types=("CryptoWallet",),
    output_types=(
        ("Transaction", "sent_transaction"),
        ("Transaction", "received_transaction"),
    ),
    api_dependencies=("etherscan.io", "rpc.nano.to"),
    rate_limit=5.0,
)


TRANSFORM_REGISTRY.register(_METADATA, collect)
