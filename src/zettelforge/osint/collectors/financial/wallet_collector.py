"""
Wallet -> Transaction collector — AGE-120 (RFC-016 §5).

Given a ``CryptoWallet`` seed, fetches its recent transactions from an
Etherscan-compatible block-explorer API and emits one ``Transaction`` per
hit, linked to the wallet via ``sent_transaction`` (wallet is the sender) or
``received_transaction`` (wallet is the recipient). A self-transfer emits
both.

Scope: EVM hex wallets (``0x...``) on the Etherscan API, and Nano (XNO)
accounts (``nano_...`` / legacy ``xrb_...``, checksum-verified) through the
``account_history`` call of a public Nano node RPC. Other addresses (e.g.
Bitcoin base58) return ``[]`` — other chains are a follow-up.

Key handling
------------
The API key is read from ``ETHERSCAN_API_KEY`` at call time and passed only
as the ``apikey`` query parameter. It is never logged. Without the key the
collector fails closed and returns ``[]`` for EVM wallets. The Nano node RPC
is keyless and read-only, so Nano accounts need no key.

No retries: AGENTS.OE Override 4 forbids silent retry. Any HTTP / parse
error logs a warning and returns ``[]``.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any

import httpx

from zettelforge.log import get_logger
from zettelforge.osint.ontology import canonicalize_tx_hash, canonicalize_wallet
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
NANO_RPC_URL = "https://node.somenano.com/proxy"
NANO_CHAIN = "nano"
_NANO_ADDRESS = re.compile(r"(?:nano|xrb)_[13][13-9a-km-uw-z]{59}")
_NANO_ALPHABET = "13456789abcdefghijkmnopqrstuwxyz"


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


def _is_nano_address(wallet: str) -> bool:
    """True for a well-formed Nano account whose Blake2b-40 checksum verifies.

    60 base32 characters = 300 bits: 4 zero padding bits, the 256-bit public
    key, then the 40-bit checksum (Blake2b-5 of the key, byte-reversed).
    """
    if not _NANO_ADDRESS.fullmatch(wallet):
        return False
    value = 0
    for char in wallet.split("_", 1)[1]:
        value = (value << 5) | _NANO_ALPHABET.index(char)
    public_key = ((value >> 40) & ((1 << 256) - 1)).to_bytes(32, "big")
    checksum = (value & ((1 << 40) - 1)).to_bytes(5, "big")
    return hashlib.blake2b(public_key, digest_size=5).digest()[::-1] == checksum


def _fetch_nano_history(wallet: str) -> list[dict[str, Any]]:
    """Call the Nano node RPC ``account_history`` (read-only, keyless).

    Returns the account's most recent send/receive entries, newest first. An
    account that never received funds answers ``"history": ""`` (or an
    ``error``), which yields ``[]``.
    """
    payload_in = {"action": "account_history", "account": wallet, "count": str(MAX_TX)}
    try:
        with httpx.Client(timeout=DEFAULT_TIMEOUT) as client:
            response = client.post(NANO_RPC_URL, json=payload_in)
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
    history = payload.get("history")
    if not isinstance(history, list):
        _logger.debug("wallet_collector_no_result", wallet=wallet, error=payload.get("error"))
        return []
    return [entry for entry in history if isinstance(entry, dict)]


def _nano_to_tuples(wallet: str, records: list[dict[str, Any]]) -> list[CollectorTuple]:
    """Map Nano ``account_history`` entries to sent/received CollectorTuples.

    Each entry is a block on ``wallet``'s own chain: ``type`` is ``send`` or
    ``receive`` and ``account`` is the counterparty. The block hash is the
    transaction id; ``amount`` is in raw (1 XNO = 10^30 raw).
    """
    out: list[CollectorTuple] = []
    seen: set[str] = set()
    for record in records[:MAX_TX]:
        kind = record.get("type")
        raw_hash = record.get("hash")
        if kind not in ("send", "receive") or not isinstance(raw_hash, str) or not raw_hash.strip():
            continue
        tx_hash = canonicalize_tx_hash(raw_hash)
        if tx_hash in seen:
            continue
        seen.add(tx_hash)
        counterparty = str(record.get("account", "")).strip()
        sender, recipient = (wallet, counterparty) if kind == "send" else (counterparty, wallet)
        props: dict[str, Any] = {"tx_hash": tx_hash, "chain": NANO_CHAIN}
        for dst, value in (
            ("from_address", sender),
            ("to_address", recipient),
            ("value", record.get("amount")),
            # local_timestamp is "0" when the node has no record of when the block arrived.
            (
                "timestamp",
                None if record.get("local_timestamp") == "0" else record.get("local_timestamp"),
            ),
            ("block", record.get("height")),
        ):
            if isinstance(value, str) and value.strip():
                props[dst] = value.strip()
        out.append(
            CollectorTuple(
                output_entity_type="Transaction",
                output_value=tx_hash,
                edge_type="sent_transaction" if kind == "send" else "received_transaction",
                from_entity_type="CryptoWallet",
                to_entity_type="Transaction",
                output_props=props,
                edge_props={},
            )
        )
    return out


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
    """Enumerate transactions for a CryptoWallet. Fail-closed without key."""
    if input_entity_type != "CryptoWallet":
        return []

    wallet = canonicalize_wallet(input_value)
    # Nano accounts go to the keyless Nano node RPC.
    if _is_nano_address(wallet):
        return _nano_to_tuples(wallet, _fetch_nano_history(wallet))

    # Otherwise EVM hex wallets only; other addresses are out of scope for this backend.
    if not wallet.startswith("0x"):
        _logger.debug("wallet_collector_non_evm", wallet=wallet)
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
    api_dependencies=("etherscan.io", "node.somenano.com"),
    rate_limit=5.0,
)


TRANSFORM_REGISTRY.register(_METADATA, collect)
