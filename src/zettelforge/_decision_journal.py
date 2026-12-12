"""Append-only local storage for the reviewed context graph."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from zettelforge.decision_models import as_utc

Record = dict[str, Any]


def stamp(instant: datetime) -> str:
    # Fixed precision and zone make the database's lexical comparisons chronological.
    return as_utc(instant).isoformat(timespec="microseconds")


def utc_now() -> datetime:
    return datetime.now(UTC)


def _load(row: sqlite3.Row) -> Record:
    return {**json.loads(row["body"]), "recorded_at": row["recorded_at"]}


class Snapshot:
    """One SQLite transaction. Order equal timestamps by insertion sequence."""

    def __init__(self, db: sqlite3.Connection, now: datetime) -> None:
        self.db = db
        self.now = now

    def cutoff(self, known_at: datetime | None) -> datetime:
        return self.now if known_at is None else min(as_utc(known_at), self.now)

    def revision(self, revision_id: str) -> Record | None:
        row = self.db.execute("SELECT * FROM events WHERE revision_id=?", (revision_id,)).fetchone()
        return _load(row) if row else None

    def latest(
        self, kind: str, domain: str, key: str, cutoff: datetime | None = None
    ) -> Record | None:
        row = self.db.execute(
            """SELECT * FROM events WHERE kind=? AND domain=? AND identity=? AND recorded_at<=?
               ORDER BY recorded_at DESC, seq DESC LIMIT 1""",
            (kind, domain, key, stamp(self.cutoff(cutoff))),
        ).fetchone()
        return _load(row) if row else None

    def heads(self, kind: str, domain: str, cutoff: datetime) -> Iterator[Record]:
        rows = self.db.execute(
            """SELECT * FROM events WHERE seq IN
               (SELECT MAX(seq) FROM events WHERE kind=? AND domain=? AND recorded_at<=?
                GROUP BY identity) ORDER BY seq DESC""",
            (kind, domain, stamp(self.cutoff(cutoff))),
        )
        for row in rows:
            yield _load(row)

    def policy_heads(self, domain: str, policy_revision: str) -> Iterator[Record]:
        """Filter on the latest case version. A backfill must not displace a later verdict."""
        rows = self.db.execute(
            """SELECT * FROM events AS d
               WHERE d.kind='decision' AND d.domain=? AND d.policy_revision=?
               AND d.seq=(SELECT seq FROM events WHERE kind='decision' AND domain=d.domain
                           AND identity=d.identity ORDER BY recorded_at DESC, seq DESC LIMIT 1)
               ORDER BY d.decided_at DESC,d.seq DESC""",
            (domain, policy_revision),
        )
        for row in rows:
            yield _load(row)

    def outgoing(self, domain: str, node: tuple[str, str], cutoff: datetime) -> Iterator[Record]:
        """Use the adjacency index, but test each candidate against the entire fact chain."""
        at = stamp(cutoff)
        rows = self.db.execute(
            """SELECT * FROM events AS edge
               WHERE edge.kind='fact' AND edge.domain=? AND edge.subject_type=? AND edge.subject=?
               AND edge.recorded_at<=?
               AND edge.seq=(SELECT seq FROM events WHERE kind='fact' AND domain=edge.domain
                             AND identity=edge.identity AND recorded_at<=?
                             ORDER BY recorded_at DESC, seq DESC LIMIT 1)
               ORDER BY edge.seq DESC""",
            (domain, *node, at, at),
        )
        for row in rows:
            yield _load(row)

    def append(self, kind: str, key: str, data: Record) -> None:
        self.db.execute(
            """INSERT INTO events(kind, domain, identity, revision_id, recorded_at, body, subject_type, subject, policy_revision, decided_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                kind,
                data["domain"],
                key,
                data.get("revision_id"),
                stamp(self.now),
                json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False),
                data.get("subject_type"),
                data.get("subject"),
                data.get("policy_revision"),
                stamp(datetime.fromisoformat(data["decided_at"])) if kind == "decision" else None,
            ),
        )


class Journal:
    """A storage root is bound once. Tenant names never become path components."""

    def __init__(
        self,
        directory: Path,
        tenant_id: str,
        clock: Callable[[], datetime],
        *,
        read_only: bool = False,
    ) -> None:
        if (
            not isinstance(tenant_id, str)
            or not tenant_id
            or len(tenant_id) > 256
            or tenant_id.strip() != tenant_id
            or not tenant_id.isprintable()
        ):
            raise ValueError("Invalid tenant identity")
        if type(read_only) is not bool:
            raise ValueError("Invalid journal mode")
        self._read_only = read_only
        self._path = directory.resolve() / "decisions.sqlite3"
        self._tenant_id = tenant_id
        self._clock = clock
        if read_only:
            # Validate the existing tenant and schema without initializing or
            # repairing a missing, empty or incomplete store.
            with self.transaction():
                pass
            return
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Create with owner-only access even when an existing data directory
        # is traversable. Windows inherits access control from the directory.
        try:
            fd = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            self._check_file()
        else:
            os.close(fd)
        with (
            closing(sqlite3.connect(self._path.as_uri() + "?mode=rw", uri=True, timeout=10)) as db,
            db,
        ):
            db.execute("BEGIN IMMEDIATE")
            tables = {
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if tables:
                if not {"events", "binding"} <= tables:
                    raise ValueError("Incomplete decision store")
                self._check_binding(db)
                return
            db.execute("""CREATE TABLE binding(
                       singleton INTEGER PRIMARY KEY CHECK(singleton=1), tenant TEXT NOT NULL,
                       schema_version INTEGER NOT NULL)""")
            db.execute("INSERT INTO binding VALUES(1,?,1)", (tenant_id,))
            self._check_binding(db)
            db.execute("""CREATE TABLE events(
                        seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, domain TEXT NOT NULL,
                        identity TEXT NOT NULL, revision_id TEXT UNIQUE,
                        recorded_at TEXT NOT NULL, body TEXT NOT NULL, subject_type TEXT, subject TEXT,
                        policy_revision TEXT, decided_at TEXT)""")
            db.execute("""CREATE INDEX policy_time ON events
                        (domain,policy_revision,decided_at DESC,seq DESC) WHERE kind='decision'""")
            db.execute("""CREATE INDEX outgoing ON events
                        (domain,subject_type,subject,seq DESC) WHERE kind='fact'""")
            db.execute("""CREATE INDEX as_of ON events
                        (kind,domain,identity,recorded_at DESC,seq DESC)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS immutable_update BEFORE UPDATE ON events
                        BEGIN SELECT RAISE(ABORT,'immutable event'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS immutable_delete BEFORE DELETE ON events
                        BEGIN SELECT RAISE(ABORT,'immutable event'); END""")

    def _check_file(self) -> None:
        if not self._path.is_file() or self._path.resolve(strict=True) != self._path:
            raise ValueError("Expected a regular journal file")
        if os.name == "posix" and self._path.stat().st_mode & 0o077:
            raise PermissionError("Restrict the decision journal to its owner before opening")

    def _check_binding(self, db: sqlite3.Connection) -> None:
        row = db.execute("SELECT tenant,schema_version FROM binding WHERE singleton=1").fetchone()
        if not row or tuple(row) != (self._tenant_id, 1):
            raise ValueError("Incompatible decision store or tenant")

    @contextmanager
    def transaction(self, *, write: bool = False) -> Iterator[Snapshot]:
        if self._read_only:
            if write:
                raise PermissionError("Read-only decision journal")
            self._check_file()
        mode = "ro" if self._read_only else "rw"
        with (
            closing(
                sqlite3.connect(self._path.as_uri() + f"?mode={mode}", uri=True, timeout=10)
            ) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            self._check_binding(db)
            now = as_utc(self._clock())
            last = db.execute("SELECT recorded_at FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            if last and stamp(now) < last[0]:
                # A regressed clock must not turn a current read into an older authorization.
                raise ValueError("Store clock moved backwards")
            yield Snapshot(db, now)
