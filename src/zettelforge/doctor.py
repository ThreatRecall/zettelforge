"""Read-only diagnostics for a ZettelForge data directory.

``python -m zettelforge.doctor`` runs four read-only checks and prints one
``[PASS]``/``[WARN]``/``[FAIL]`` line per check, exiting 1 when any check
fails. It never constructs a MemoryManager and writes nothing, so it is safe
to run against a live store at any time.

Checks:
  config    -- configuration loads and embedding settings are self-consistent
  storage   -- ``<data-dir>/zettelforge.db`` exists and its ``notes`` rows are
               readable through a read-only SQLite connection
  index     -- the ``vectordb`` Lance tables agree with the SQLite note count
               (drift is what ``scripts/rebuild_index.py`` repairs)
  embedding -- ``get_embedding()`` returns a vector that passes
               ``is_valid_embedding()`` (the mock provider is reported as a
               warning because it is not semantic)
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

from zettelforge.config import get_config
from zettelforge.log import without_file_logging
from zettelforge.memory_store import get_default_data_dir, lance_table_names
from zettelforge.vector_memory import (
    get_embedding,
    get_embedding_provider,
    get_embedding_url,
    is_valid_embedding,
)

PASS = "PASS"  # noqa: S105 — diagnostic status
WARN = "WARN"
FAIL = "FAIL"

# The only branches _compute_embedding() in vector_memory supports.
_SUPPORTED_PROVIDERS = ("mock", "fastembed", "ollama")
_PROBE_TEXT = "zettelforge doctor embedding probe"


@dataclass
class Check:
    """One diagnostic result: a name, a status, a detail and a remediation hint."""

    name: str
    status: str
    detail: str
    hint: str = ""

    def line(self) -> str:
        text = f"[{self.status}] {self.name}: {self.detail}"
        if self.hint:
            text += f" — hint: {self.hint}"
        return text


def _check_config() -> Check:
    try:
        get_config()
    except Exception as exc:  # Report any config load failure.
        return Check(
            "config",
            FAIL,
            f"configuration failed to load: {exc}",
            "Fix config.yaml or the ZETTELFORGE_* environment overrides",
        )
    provider = get_embedding_provider()
    if provider not in _SUPPORTED_PROVIDERS:
        return Check(
            "config",
            FAIL,
            f"unsupported embedding provider {provider!r}",
            "Set embedding.provider (or ZETTELFORGE_EMBEDDING_PROVIDER) to "
            "mock, fastembed, or ollama",
        )
    dimensions = get_config().embedding.dimensions
    if not isinstance(dimensions, int) or dimensions <= 0:
        return Check(
            "config",
            FAIL,
            f"embedding.dimensions must be a positive integer, got {dimensions!r}",
            "Set embedding.dimensions in config.yaml",
        )
    if provider == "ollama" and not get_embedding_url():
        return Check(
            "config",
            FAIL,
            "embedding.url is empty for the ollama provider",
            "Set AMEM_EMBEDDING_URL (or embedding.url in config.yaml) to the "
            "embedding server endpoint",
        )
    return Check(
        "config",
        PASS,
        f"config loads; provider={provider}, dimensions={dimensions}",
    )


def _storage_busy(db_path: Path) -> Check:
    return Check(
        "storage",
        WARN,
        f"could not read a stable WAL view of {db_path}",
        "Retry once the current SQLite write or checkpoint finishes",
    )


def _check_storage(data_dir: Path) -> tuple[Check, int | None]:
    """Read the note count through a read-only SQLite connection."""
    db_path = data_dir / "zettelforge.db"
    if not db_path.is_file():
        return (
            Check(
                "storage",
                WARN,
                f"no SQLite store at {db_path}",
                f"Run ZettelForge once to create {db_path}, or point --data-dir "
                "at an existing data directory",
            ),
            None,
        )
    try:
        # In WAL mode SQLite can create sidecars even through a read-only
        # connection. An immutable view is safe for a checkpointed file only
        # while its identity and metadata are stable and no WAL appears.
        wal = db_path.with_name(f"{db_path.name}-wal")
        shm = db_path.with_name(f"{db_path.name}-shm")
        original = db_path.stat()
        with db_path.open("rb") as stream:
            wal_mode = stream.read(20)[18:20] == b"\x02\x02"
        uri = db_path.resolve().as_uri() + "?mode=ro"
        checkpointed = wal_mode and not wal.exists() and not shm.exists()
        if checkpointed:
            uri += "&immutable=1"
        elif wal_mode and not (wal.is_file() and shm.is_file()):
            return _storage_busy(db_path), None
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            (count,) = conn.execute("SELECT COUNT(*) FROM notes").fetchone()
        if checkpointed:
            final = db_path.stat()
            if (
                original.st_ino != final.st_ino
                or original.st_size != final.st_size
                or original.st_mtime_ns != final.st_mtime_ns
                or wal.exists()
                or shm.exists()
            ):
                return _storage_busy(db_path), None
    except (OSError, sqlite3.Error) as exc:
        return (
            Check(
                "storage",
                FAIL,
                f"cannot read notes from {db_path}: {exc}",
                f"Inspect {db_path} with a SQLite shell; restore from a backup if it is corrupt",
            ),
            None,
        )
    return Check("storage", PASS, f"{count} notes in {db_path}"), int(count)


def _check_index(data_dir: Path, storage_count: int | None) -> Check:
    """Compare the Lance notes_* row counts against the SQLite note count."""
    lance_dir = data_dir / "vectordb"
    if not lance_dir.is_dir():
        if not storage_count:
            return Check("index", PASS, "no vector index yet (nothing to compare)")
        return Check(
            "index",
            FAIL,
            f"missing vector index at {lance_dir} for {storage_count} stored notes",
            "Run scripts/rebuild_index.py to build the LanceDB index",
        )
    try:
        import lancedb

        db = lancedb.connect(str(lance_dir))
        index_count = sum(
            db.open_table(name).count_rows()
            for name in lance_table_names(db)
            if name.startswith("notes_")
        )
    except Exception as exc:  # Report unreadable indexes.
        return Check(
            "index",
            FAIL,
            f"cannot read LanceDB index at {lance_dir}: {exc}",
            "Run scripts/rebuild_index.py to rebuild the index",
        )
    if storage_count is None:
        return Check(
            "index",
            WARN,
            f"{index_count} indexed vectors but no SQLite note count to compare against",
            f"Expected a zettelforge.db beside {lance_dir}",
        )
    if index_count != storage_count:
        return Check(
            "index",
            FAIL,
            f"storage={storage_count} notes, index={index_count} vectors",
            "Run scripts/rebuild_index.py to resync the LanceDB index with SQLite",
        )
    return Check("index", PASS, f"index in sync ({index_count} vectors)")


def _check_embedding() -> Check:
    provider = get_embedding_provider()
    if provider not in _SUPPORTED_PROVIDERS:
        return Check(
            "embedding",
            FAIL,
            f"unsupported embedding provider {provider!r}",
            "Set ZETTELFORGE_EMBEDDING_PROVIDER to mock, fastembed, or ollama",
        )
    try:
        vector = get_embedding(_PROBE_TEXT)
        valid = is_valid_embedding(vector)
    except Exception as exc:  # Report provider errors.
        return Check(
            "embedding",
            FAIL,
            f"embedding probe raised {exc}",
            f"Check the {provider} provider setup or switch ZETTELFORGE_EMBEDDING_PROVIDER",
        )
    if not valid:
        if provider == "ollama":
            return Check(
                "embedding",
                FAIL,
                f"provider {provider!r} returned no usable vector",
                "Check AMEM_EMBEDDING_URL points at a running embedding server",
            )
        return Check(
            "embedding",
            FAIL,
            f"provider {provider!r} returned no usable vector",
            f"Check the {provider} provider setup or switch ZETTELFORGE_EMBEDDING_PROVIDER",
        )
    if provider == "mock":
        return Check(
            "embedding",
            WARN,
            f"provider 'mock' returned a valid {len(vector)}-dimensional vector, "
            "but mock embeddings are not semantic",
            "Set ZETTELFORGE_EMBEDDING_PROVIDER to fastembed or ollama for semantic retrieval",
        )
    return Check(
        "embedding",
        PASS,
        f"provider {provider!r} returned a valid {len(vector)}-dimensional vector",
    )


def run_checks(data_dir: Path | str | None = None) -> list[Check]:
    """Run all four checks against ``data_dir`` without writing anything."""
    data_dir = Path(data_dir or get_default_data_dir())
    with without_file_logging():
        config_check = _check_config()
        storage_check, storage_count = _check_storage(data_dir)
        checks = [
            config_check,
            storage_check,
            _check_index(data_dir, storage_count),
            _check_embedding(),
        ]
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m zettelforge.doctor",
        description="Read-only diagnostics for a ZettelForge data directory.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="ZettelForge data directory (default: the AMEM_DATA_DIR default)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit a machine-readable JSON report instead of status lines",
    )
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir or get_default_data_dir())
    checks = run_checks(data_dir)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": all(check.status != FAIL for check in checks),
                    "data_dir": str(data_dir),
                    "checks": [asdict(check) for check in checks],
                }
            )
        )
    else:
        for check in checks:
            print(check.line())
    return 1 if any(check.status == FAIL for check in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
