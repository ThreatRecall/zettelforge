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

Consent
-------
Every lookup tells NetAPI which domain or address is being investigated, so
the collector is off by default. It sends nothing until the operator sets
``ZETTELFORGE_OSINT_NETAPI=1``. An API key alone does not enable it, and the
gate also covers dry runs (``persist=False``), which call the collector too.

Only public values leave the machine: globally routable IPv4 addresses and
ASCII domain names (IDNs in punycode) outside the special-use and common
private suffixes.

Answers
-------
An answer is used only when it names the requested value and type. A listing
must match the seed itself or, for a domain, one of its parent domains.
Anything else is dropped before a tuple is built. Response size, the number
of hosted domains and nameservers and the length of text fields are capped.

Key handling
------------
The two lookups need ``NETAPI_API_KEY`` (a free NetAPI account is enough).
The key is read at call time and sent only in the ``Authorization`` header.
Logs carry the API method, the HTTP status and the error type. They never
carry the key, the seed or text from the provider.

No retries: AGENTS.OE Override 4 forbids silent retry. Any HTTP / parse
error logs a warning and the affected lookup returns no tuples.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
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

ENABLE_FLAG = "ZETTELFORGE_OSINT_NETAPI"
API_KEY_ENV = "NETAPI_API_KEY"
API_URL = "https://netapi.com/api-json/"
USER_AGENT = "ZettelForge-OSINT"
DEFAULT_TIMEOUT = 15.0

MAX_RESPONSE_BYTES = 1_000_000
MAX_HOSTED_DOMAINS = 200
MAX_NAMESERVERS = 20
MAX_TEXT_LENGTH = 200
MAX_ASN = 4_294_967_295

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

# Special-use names (RFC 6761 and later) and suffixes common in private networks.
_NON_PUBLIC_SUFFIXES = frozenset(
    {
        "alt",
        "arpa",
        "corp",
        "example",
        "home",
        "internal",
        "intranet",
        "invalid",
        "lan",
        "local",
        "localdomain",
        "localhost",
        "mail",
        "onion",
        "private",
        "test",
    }
)
_LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
_LISTING_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2}:\d{2} UTC)?")


def _is_enabled() -> bool:
    return os.environ.get(ENABLE_FLAG, "").strip().lower() in ("1", "true", "yes")


def _public_domain(raw: object) -> str | None:
    """Canonical form of a public domain name, or None for anything else."""
    if not isinstance(raw, str):
        return None
    domain = canonicalize_domain(raw)
    labels = domain.split(".")
    if len(domain) > 253 or len(labels) < 2:
        return None
    if not all(_LABEL.fullmatch(label) for label in labels):
        return None
    if labels[-1].isdigit() or labels[-1] in _NON_PUBLIC_SUFFIXES:
        return None
    return domain


def _ipv4(raw: object) -> ipaddress.IPv4Address | None:
    if not isinstance(raw, str):
        return None
    try:
        return ipaddress.IPv4Address(raw.strip())
    except ValueError:
        return None


def _clean_text(raw: object) -> str | None:
    """Printable, length-capped provider text for a node or edge property."""
    if not isinstance(raw, str):
        return None
    text = "".join(ch for ch in raw if ch.isprintable()).strip()
    return text[:MAX_TEXT_LENGTH] or None


def _fetch(
    method: str, params: dict[str, str], api_key: str | None = None
) -> dict[str, Any] | None:
    """Call one NetAPI JSON API method. Returns the parsed answer, or None.

    The body is read in chunks and dropped once it passes
    ``MAX_RESPONSE_BYTES``. Redirects are not followed.
    """
    headers = {"User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    body = bytearray()
    try:
        with (
            httpx.Client(timeout=DEFAULT_TIMEOUT, follow_redirects=False) as client,
            client.stream(
                "GET", API_URL, params={"method": method, **params}, headers=headers
            ) as response,
        ):
            if response.status_code != 200:
                _logger.warning(
                    "netapi_collector_http_error",
                    method=method,
                    status_code=response.status_code,
                )
                return None
            for chunk in response.iter_bytes():
                body += chunk
                if len(body) > MAX_RESPONSE_BYTES:
                    _logger.warning("netapi_collector_response_too_large", method=method)
                    return None
        payload = json.loads(bytes(body))
    except httpx.HTTPError as exc:
        _logger.warning(
            "netapi_collector_http_error",
            method=method,
            error_type=exc.__class__.__name__,
        )
        return None
    except (ValueError, RecursionError) as exc:  # not JSON, or nested too deeply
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


def _mismatch(method: str) -> list[CollectorTuple]:
    """An answer about something else: log it and use none of it."""
    _logger.warning("netapi_collector_answer_mismatch", method=method)
    return []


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


def _listing_props(record: dict[str, Any], matched_value: str) -> dict[str, Any]:
    """Edge properties of a listing. Fields of an unexpected type are left out."""
    props: dict[str, Any] = {"matched_value": matched_value}
    if isinstance(record.get("listed_now"), bool):
        props["listed_now"] = record["listed_now"]
    for key in ("first_seen", "last_seen"):
        value = record.get(key)
        if isinstance(value, str) and _LISTING_DATE.fullmatch(value):
            props[key] = value
    for key in ("block_reason", "threat_type"):
        text = _clean_text(record.get(key))
        if text:
            props[key] = text
    return props


def _check_domain(domain: str) -> list[CollectorTuple]:
    """compromised-check for a domain: one ``listed_in`` tuple when it is or was listed."""
    record = _fetch("compromised-check", {"value": domain})
    if record is None:
        return []
    if record.get("type") != "domain" or _public_domain(record.get("value")) != domain:
        return _mismatch("compromised-check")
    if record.get("listed_ever") is not True:
        return []
    # A subdomain is reported with the listed parent domain it belongs to.
    matched = _public_domain(record.get("matched_value"))
    if matched is None or not (domain == matched or domain.endswith(f".{matched}")):
        return _mismatch("compromised-check")
    return [_listing_tuple("DomainName", DOMAIN_BLOCKLIST, _listing_props(record, matched))]


def _check_ip(ip: ipaddress.IPv4Address) -> list[CollectorTuple]:
    """compromised-check for an address: one ``listed_in`` tuple when it is or was listed."""
    record = _fetch("compromised-check", {"value": str(ip)})
    if record is None:
        return []
    if record.get("type") != "ip" or _ipv4(record.get("value")) != ip:
        return _mismatch("compromised-check")
    if record.get("listed_ever") is not True:
        return []
    if _ipv4(record.get("matched_value")) != ip:
        return _mismatch("compromised-check")
    return [_listing_tuple("IPv4Address", IP_BLOCKLIST, _listing_props(record, str(ip)))]


def _asn_tuple(network: object, edge_props: dict[str, Any]) -> CollectorTuple | None:
    """ASNumber ``part_of_as`` tuple from a NetAPI ``network`` object."""
    if not isinstance(network, dict):
        return None
    raw_asn = network.get("asn")
    if isinstance(raw_asn, bool) or not isinstance(raw_asn, (int, str)):
        return None
    try:
        asn = canonicalize_asn(raw_asn)
    except ValueError:
        return None
    if int(asn) > MAX_ASN:
        return None
    props: dict[str, Any] = {"number": int(asn)}
    name = _clean_text(network.get("name"))
    if name:
        props["name"] = name
    return CollectorTuple(
        output_entity_type="ASNumber",
        output_value=asn,
        edge_type="part_of_as",
        from_entity_type="IPv4Address",
        to_entity_type="ASNumber",
        output_props=props,
        edge_props=edge_props,
    )


def _lookup_ip(ip: ipaddress.IPv4Address, api_key: str) -> list[CollectorTuple]:
    """lookup-ip: domains hosted on the address and its AS."""
    record = _fetch("lookup-ip", {"ip": str(ip), "limit": str(MAX_HOSTED_DOMAINS)}, api_key)
    if record is None:
        return []
    if _ipv4(record.get("ip")) != ip:
        return _mismatch("lookup-ip")
    out: list[CollectorTuple] = []
    seen: set[str] = set()
    domains = record.get("domains")
    for item in domains[:MAX_HOSTED_DOMAINS] if isinstance(domains, list) else []:
        domain = _public_domain(item.get("domain")) if isinstance(item, dict) else None
        if domain is None or domain in seen:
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
    if record is None:
        return []
    if _public_domain(record.get("domain")) != domain:
        return _mismatch("lookup-domain")
    if record.get("found") is not True:
        return []
    out: list[CollectorTuple] = []
    parsed_ip = _ipv4(record.get("ip"))
    if parsed_ip is not None:
        out.append(
            CollectorTuple(
                output_entity_type="IPv4Address",
                output_value=str(parsed_ip),
                edge_type="resolves_to",
                from_entity_type="DomainName",
                to_entity_type="IPv4Address",
                output_props={"value": str(parsed_ip)},
                edge_props={},
            )
        )
    dns = record.get("dns")
    seen: set[str] = set()
    for raw_ns in dns[:MAX_NAMESERVERS] if isinstance(dns, list) else []:
        nsdname = _public_domain(raw_ns)
        if nsdname is None or nsdname in seen:
            continue
        seen.add(nsdname)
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
    if parsed_ip is not None:
        # The IP is neither the seed nor the output here: name it in edge_props.
        asn = _asn_tuple(record.get("network"), {"ip": str(parsed_ip)})
        if asn is not None:
            out.append(asn)
    return out


def collect(input_entity_type: str, input_value: str) -> list[CollectorTuple]:
    """Run the NetAPI lookups for a DomainName or IPv4Address seed.

    Returns ``[]`` without any request unless ``ZETTELFORGE_OSINT_NETAPI=1``.
    ``lookup-domain`` / ``lookup-ip`` also need ``NETAPI_API_KEY``. Values
    that are not public and other input types return ``[]``.
    """
    if input_entity_type not in ("DomainName", "IPv4Address"):
        return []
    if not _is_enabled():
        _logger.debug("netapi_collector_gated_off", flag=ENABLE_FLAG)
        return []

    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        _logger.debug("netapi_collector_no_api_key", env=API_KEY_ENV)

    if input_entity_type == "DomainName":
        domain = _public_domain(input_value)
        if domain is None:
            _logger.debug("netapi_collector_not_public", input_type=input_entity_type)
            return []
        out = _check_domain(domain)
        if api_key:
            out.extend(_lookup_domain(domain, api_key))
        return out

    ip = _ipv4(input_value)
    if ip is None or not ip.is_global or ip.is_multicast:
        _logger.debug("netapi_collector_not_public", input_type=input_entity_type)
        return []
    out = _check_ip(ip)
    if api_key:
        out.extend(_lookup_ip(ip, api_key))
    return out


_METADATA = TransformMetadata(
    name="netapi_collector",
    description=(
        "NetAPI (off until ZETTELFORGE_OSINT_NETAPI=1): compromised-feed check for a "
        "domain or IPv4 address; with NETAPI_API_KEY, reverse IP and domain lookups."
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
