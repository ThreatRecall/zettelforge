---
title: "Passive OSINT Enrichment"
description: "Run the RFC-016 OSINT executor, persist collector output into the knowledge graph, and keep active scanning gated behind explicit opt-in."
diataxis_type: "how-to"
audience: "Python developers and CTI operators using ZettelForge"
tags: [osint, enrichment, knowledge-graph, dns, whois, bgp, passive-recon]
last_updated: "2026-12-01"
version: "2.9.0"
---

# Passive OSINT Enrichment

ZettelForge ships a passive OSINT executor that runs registered collectors, validates each tuple against the ontology, canonicalizes entity values, and persists nodes and edges into the knowledge graph. OSINT collectors are strictly opt-in and are never auto-triggered by `remember()`.

## Install

Install the OSINT extra when you need DNS, WHOIS, IP/ASN, or username enrichment:

```bash
pip install "zettelforge[osint]"
```

The base package already includes `httpx`, so passive BGPView, HIBP (when keyed), and blockchain wallet explorer lookups work without extra HTTP libraries. The OSINT extra adds `dnspython` (Python 3.11+), `python-whois`, `ipwhois`, and `sherlock-project`.

> [!NOTE]
> **Maigret temporarily disabled (v2.9.0):** `maigret_collector` is disabled due to [CVE-2026-126190](https://github.com/advisories/GHSA-mmhr-3c5m-f64f) in its upstream SoupSieve dependency constraint. Calls return no records and log `maigret_collector_disabled` without importing Maigret or sending network requests. See [Security Update 2.9.0](../security-update-2.9.0.md).

## Run a passive enrichment

```python
from zettelforge.osint import run_osint_collection

result = run_osint_collection("DomainName", "Example.COM.")
print(result.canonical_input_value)  # example.com
print(result.persisted_count)
print(result.error_count)
```

The executor accepts these seed types (`SUPPORTED_SEED_TYPES`): `DomainName`, `IPv4Address`, `IPv6Address`, `ASNumber`, `Netblock`, `EmailAddress`, `Alias`, and `CryptoWallet`.

Common passive flows:

- `DomainName` seeds drive DNS, WHOIS, and certificate transparency collectors.
- `IPv4Address` and `IPv6Address` seeds drive WHOIS enrichment.
- `ASNumber` seeds drive passive BGP prefix lookups.
- `EmailAddress` seeds drive breach lookups (e.g. HIBP when an API key is configured).
- `Alias` seeds drive username/account discovery collectors (e.g. Sherlock; Maigret disabled in v2.9.0).
- `CryptoWallet` seeds use Etherscan for EVM addresses when `ETHERSCAN_API_KEY` is set. Nano (XNO) has a separate opt-in.

## Look up Nano transactions

Nano lookups are off by default. Set `ZETTELFORGE_NANO_PROVIDER=nano.to` in the process running the collector only if you can share the account with [Nano.to](https://docs.nano.to/nano-rpc). This applies to **every** eligible Nano wallet in that process, including dry runs with `persist=False`. Unset the variable to disable lookups. No API key is sent to Nano.to.

The collector verifies address checksums and treats `xrb_` and `nano_` spellings as one wallet for new collections. It requests one [account history](https://docs.nano.org/commands/rpc-protocol/#account_history) page of up to 100 blocks. It keeps sends and receives that the provider reports as confirmed. The transaction and edge record `provider` and `confirmed`. This is evidence from one service and needs independent corroboration for high-stakes decisions.

Transaction `value` holds the raw integer as a string. `value_xno` is its exact decimal equivalent in XNO (10³⁰ raw per XNO). A missing or zero node timestamp is omitted.

Check `result.error_count` before interpreting an empty result. A disabled provider, failed request, account mismatch or malformed page reports an error and yields no transactions. An empty history or a page containing only unconfirmed blocks returns zero transactions without an error. With persistence enabled the executor can still record the seed wallet.

## Dry-run or narrow scope

Pass `persist=False` to validate collector output without writing to the knowledge graph:

```python
from zettelforge.osint import run_osint_collection

result = run_osint_collection("ASNumber", "AS15169", persist=False)
```

Use `collector_names=(...)` when you want to run only specific collectors from the registry.

## Safety controls

Active port scanning stays disabled unless the operator explicitly enables it:

```bash
export ZETTELFORGE_OSINT_ACTIVE_SCAN=1
```

Without that flag, the port scanner returns an empty result and no probe is sent. Keep that flag unset unless you own the target network or have explicit authorization to scan it.

## What gets persisted

The executor writes canonical entity values to the graph, so duplicate spellings collapse onto the same nodes. For example, `AS15169` and `15169` resolve to the same canonical ASN node, and alternate domain spellings register as aliases for the same canonical domain node.

Errors are collected per collector or tuple. A single failing collector does not abort the run.
