# Check ODYSAFE-style note references in ZettelForge

Can an analyst edit a source report and later remove it without changing an
indicator note that has the same numeric ID? This executable check exercises
the SQLite storage methods involved in that workflow.

## Run on synthetic data

From the ZettelForge checkout, run the following command.

```bash
uv run --no-project examples/odysafe/check_storage.py
```

The script pins ZettelForge 2.13.1. The first run can download Python and
package dependencies. Once they are cached, repeat with
`uv run --offline --no-project examples/odysafe/check_storage.py`.
The check itself needs no model, credentials, network connection or ODYSAFE
installation. It uses a temporary directory for the database and logs.

Expected output on success

```text
ZettelForge 2.13.1 | SQLite | synthetic notes
PASS  odysafe:source:42 retained its ID across an edit and reopen.
PASS  After deleting the source, odysafe:ioc:42 and its mapping remained.
```

The check seeds two notes with different source types and the same example
domain. It looks up the full source reference, updates that note and its
domain mapping, and checks the recent list, content, domain and marking after
reopening SQLite. It then deletes only the synthetic source and reopens again
to verify both lookups and the indicator's mapping. The example explicitly
reuses the note ID. Applications must handle duplicate source references.

## Scope

At the reviewed [ODYSAFE-CTI revision](https://github.com/Odysafe/ODYSAFE-CTI/tree/f19f8d5874eebcd7b4f6a21cb8c1643cb140e0d4),
the [dependency lock](https://github.com/Odysafe/ODYSAFE-CTI/blob/f19f8d5874eebcd7b4f6a21cb8c1643cb140e0d4/scripts/requirements.lock)
pins ZettelForge 2.8.0. The example uses the [reference format](https://github.com/Odysafe/ODYSAFE-CTI/blob/f19f8d5874eebcd7b4f6a21cb8c1643cb140e0d4/cti-platform/modules/cross_index.py)
and selected public storage calls from the [bridge](https://github.com/Odysafe/ODYSAFE-CTI/blob/f19f8d5874eebcd7b4f6a21cb8c1643cb140e0d4/cti-platform/modules/zettelforge_bridge.py#L605-L820).
It seeds SQLite directly instead of invoking the bridge's `MemoryManager.remember`
path. It reads neither existing user data nor upstream code.

A pass covers a fresh 2.13.1 store only. Before proposing an upgrade, use
the [upgrade guide](../../docs/how-to/upgrade.md) and a disposable copy to
test an existing 2.8.0 store, ODYSAFE's cross-reference status and content
hashes, private indexing calls, offline Nomic model, LanceDB recall, restart
and rollback. SQLite lookup results alone cannot establish deletion across
other indexes or backups.
