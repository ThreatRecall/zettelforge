"""
NetAPI collector (RFC-016 §5).

Queries the NetAPI JSON API (https://netapi.com/api-json/) for a
``DomainName`` or ``IPv4Address`` seed.

- ``compromised-check`` (no key): is the domain or IP in the NetAPI
  compromised domain / IP feeds? A listing is emitted as a ``listed_in``
  edge to a ``Blocklist`` node, with the listing dates and reason on the
  edge.
- ``lookup-ip`` (key): reverse IP. Emits the domains hosted on an IPv4
  address (``hosts``) and the AS that announces it (``part_of_as``). Hosted
  domains that are in the compromised domain feed also get ``listed_in``.
- ``lookup-domain`` (key): emits the server IP (``resolves_to``), the
  nameservers (``ns_for``) and the AS of the server IP (``part_of_as``).

Key handling
------------
The two lookups need ``NETAPI_API_KEY`` (a free NetAPI account is enough).
The key is read at call time and sent only in the ``Authorization`` header.
It is never logged. Without the key only ``compromised-check`` runs.

No retries: AGENTS.OE Override 4 forbids silent retry. Any HTTP / parse
error (incl. 401 / 429 with their JSON error codes) logs a warning and the
affected lookup returns no tuples.
"""

from __future__ import annotations

import ipaddress
import os
from typing import Any

import httpx

from zettelforge.log import get_logger
from zettelforge.osint.ontology import canonicalize_asn, canonicalize_domain
from zettelforge.osint.transform_registry import (
    TRANSFORM_REGISTRY,
    CollectorTuple,
    TransformMetadata,
)

_logger = get_logger("zettelforge.osint.collectors.netapi")

API_KEY_ENV = "NETAPI_API_KEY"
API_URL = "https://netapi.com/api-json/"
USER_AGENT = "ZettelForge-OSINT"
DEFAULT_TIMEOUT = 15.0

# Blocklist nodes the compromised-check answers point to: (node value, props).
DOMAIN_BLOCKLIST = (
    "netapi-compromised-domains",
    {
        "name": "NetAPI compromised domains",
        "provider": "NetAPI",
        "url": "https://netapi.com/api2/netapi-compromised-domains.txt",
        "page": "https://netapi.com/compromised-urls/",
    },
)
IP_BLOCKLIST = (
    "netapi-compromised-ips",
    {
        "name": "NetAPI compromised IPs",
        "provider": "NetAPI",
        "url": "https://netapi.com/api2/netapi-compromised-ips.txt",
        "page": "https://netapi.com/compromised-ips/",
    },
)

# compromised-check answer fields copied onto the listed_in edge.
_LISTING_FIELDS = (
    "listed_now",
    "first_seen",
    "last_seen",
    "block_reason",
    "threat_type",
    "matched_value",
)


def _fetch(
    method: str, params: dict[str, str], api_key: str | None = None
) -> dict[str, Any] | None:
    """Call one NetAPI JSON API method. Returns the parsed answer, or None.

    The API key travels only in the ``Authorization`` header and is never
    logged. Error answers (``{"error": {"code": ...}}``) are logged with their
    HTTP status and code.
    """
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        with httpx.Client(timeout=DEFAULT_TIMEOUT) as client:
            response = client.get(API_URL, params={"method": method, **params}, headers=headers)
            if response.status_code != 200:
                error_code = None
                try:
                    body = response.json()
                    if isinstance(body, dict) and isinstance(body.get("error"), dict):
                        error_code = body["error"].get("code")
                except ValueError:
                    pass
                _logger.warning(
                    "netapi_collector_http_error",
                    method=method,
                    status_code=response.status_code,
                    error_code=error_code,
                )
                return None
            payload = response.json()
    except httpx.HTTPError as exc:
        _logger.warning(
            "netapi_collector_http_error",
            method=method,
            error_type=exc.__class__.__name__,
        )
        return None
    except ValueError as exc:  # JSON decode error
        _logger.warning(
            "netapi_collector_json_error",
            method=method,
            error_type=exc.__class__.__name__,
        )
        return None
    if not isinstance(payload, dict):
        _logger.warning("netapi_collector_unexpected_shape", method=method)
        return None
    return payload


def _listing_tuple(
    from_entity_type: str,
    blocklist: tuple[str, dict[str, str]],
    edge_props: dict[str, Any],
) -> CollectorTuple:
    value, props = blocklist
    return CollectorTuple(
        output_entity_type="Blocklist",
        output_value=value,
        edge_type="listed_in",
        from_entity_type=from_entity_type,
        to_entity_type="Blocklist",
        output_props=dict(props),
        edge_props=edge_props,
    )


def _check_compromised(entity_type: str, value: str) -> list[CollectorTuple]:
    """compromised-check: one ``listed_in`` tuple when the value is or was listed."""
    record = _fetch("compromised-check", {"value": value})
    if record is None or record.get("listed_ever") is not True:
        return []
    edge_props = {key: record[key] for key in _LISTING_FIELDS if record.get(key) is not None}
    blocklist = IP_BLOCKLIST if entity_type == "IPv4Address" else DOMAIN_BLOCKLIST
    return [_listing_tuple(entity_type, blocklist, edge_props)]


def _asn_tuple(network: object, edge_props: dict[str, Any]) -> CollectorTuple | None:
    """ASNumber ``part_of_as`` tuple from a NetAPI ``network`` object."""
    if not isinstance(network, dict):
        return None
    raw_asn = network.get("asn")
    if not isinstance(raw_asn, (int, str)):
        return None
    try:
        asn = canonicalize_asn(raw_asn)
    except ValueError:
        return None
    props: dict[str, Any] = {"number": int(asn)}
    name = network.get("name")
    if isinstance(name, str) and name.strip():
        props["name"] = name.strip()
    return CollectorTuple(
        output_entity_type="ASNumber",
        output_value=asn,
        edge_type="part_of_as",
        from_entity_type="IPv4Address",
        to_entity_type="ASNumber",
        output_props=props,
        edge_props=edge_props,
    )


def _lookup_ip(ip: str, api_key: str) -> list[CollectorTuple]:
    """lookup-ip: domains hosted on the address and its AS."""
    record = _fetch("lookup-ip", {"ip": ip}, api_key)
    if record is None:
        return []
    out: list[CollectorTuple] = []
    seen: set[str] = set()
    domains = record.get("domains")
    for item in domains if isinstance(domains, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("domain"), str):
            continue
        domain = canonicalize_domain(item["domain"])
        if not domain or domain in seen:
            continue
        seen.add(domain)
        out.append(
            CollectorTuple(
                output_entity_type="DomainName",
                output_value=domain,
                edge_type="hosts",
                from_entity_type="IPv4Address",
                to_entity_type="DomainName",
                output_props={"value": domain},
                edge_props={},
            )
        )
        if item.get("in_compromised_feed") is True:
            out.append(
                _listing_tuple(
                    "DomainName", DOMAIN_BLOCKLIST, {"domain": domain, "listed_now": True}
                )
            )
    asn = _asn_tuple(record.get("network"), {})
    if asn is not None:
        out.append(asn)
    return out


def _lookup_domain(domain: str, api_key: str) -> list[CollectorTuple]:
    """lookup-domain: server IP, nameservers and the AS of the server IP."""
    record = _fetch("lookup-domain", {"domain": domain}, api_key)
    if record is None or record.get("found") is not True:
        return []
    out: list[CollectorTuple] = []
    ip: str | None = None
    raw_ip = record.get("ip")
    if isinstance(raw_ip, str):
        try:
            ip = str(ipaddress.IPv4Address(raw_ip.strip()))
        except ValueError:
            ip = None
    if ip:
        out.append(
            CollectorTuple(
                output_entity_type="IPv4Address",
                output_value=ip,
                edge_type="resolves_to",
                from_entity_type="DomainName",
                to_entity_type="IPv4Address",
                output_props={"value": ip},
                edge_props={},
            )
        )
    dns = record.get("dns")
    for raw_ns in dns if isinstance(dns, list) else []:
        if not isinstance(raw_ns, str):
            continue
        nsdname = canonicalize_domain(raw_ns)
        if not nsdname:
            continue
        out.append(
            CollectorTuple(
                output_entity_type="NSRecord",
                output_value=nsdname,
                edge_type="ns_for",
                from_entity_type="DomainName",
                to_entity_type="NSRecord",
                output_props={"nsdname": nsdname},
                edge_props={},
            )
        )
    if ip:
        # The IP is neither the seed nor the output here: name it in edge_props.
        asn = _asn_tuple(record.get("network"), {"ip": ip})
        if asn is not None:
            out.append(asn)
    return out


def collect(input_entity_type: str, input_value: str) -> list[CollectorTuple]:
    """Run the NetAPI lookups for a DomainName or IPv4Address seed.

    ``compromised-check`` always runs. ``lookup-domain`` / ``lookup-ip`` run
    only when ``NETAPI_API_KEY`` is set. Other input types return ``[]``.
    """
    api_key = os.environ.get(API_KEY_ENV)
    if input_entity_type == "DomainName":
        domain = canonicalize_domain(input_value)
        if not domain:
            return []
        out = _check_compromised("DomainName", domain)
        if api_key:
            out.extend(_lookup_domain(domain, api_key))
        else:
            _logger.debug("netapi_collector_no_api_key", env=API_KEY_ENV)
        return out
    if input_entity_type == "IPv4Address":
        try:
            parsed = ipaddress.IPv4Address(input_value.strip())
        except ValueError:
            _logger.debug("netapi_invalid_ip", ip=input_value)
            return []
        # Private / reserved / documentation addresses are never in the feeds.
        if not parsed.is_global:
            _logger.debug("netapi_skip_non_global_ip", ip=str(parsed))
            return []
        ip = str(parsed)
        out = _check_compromised("IPv4Address", ip)
        if api_key:
            out.extend(_lookup_ip(ip, api_key))
        else:
            _logger.debug("netapi_collector_no_api_key", env=API_KEY_ENV)
        return out
    return []


_METADATA = TransformMetadata(
    name="netapi_collector",
    description=(
        "NetAPI: compromised-feed check for a domain or IPv4 address (no key); "
        "with NETAPI_API_KEY, reverse IP and domain lookups."
    ),
    input_types=("DomainName", "IPv4Address"),
    output_types=(
        ("Blocklist", "listed_in"),
        ("DomainName", "hosts"),
        ("IPv4Address", "resolves_to"),
        ("NSRecord", "ns_for"),
        ("ASNumber", "part_of_as"),
    ),
    api_dependencies=("netapi.com",),
    # The free compromised-check allows 30 requests a minute without a key.
    rate_limit=0.5,
)


TRANSFORM_REGISTRY.register(_METADATA, collect)
