# /// script
# requires-python = ">=3.11"
# dependencies = ["zettelforge==2.13.1"]
# ///
"""Run a synthetic SQLite check for the note operations used by ODYSAFE-CTI."""

from __future__ import annotations

import logging
import os
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

SOURCE = "odysafe:source:42"
INDICATOR = "odysafe:ioc:42"


def check(ok: bool, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def exercise(directory: Path) -> None:
    # Import only after the script has isolated the data and log directories.
    from zettelforge import __version__
    from zettelforge.note_schema import Content, Embedding, MemoryNote, Metadata, Semantic
    from zettelforge.sqlite_backend import SQLiteBackend

    def note(ref: str, kind: str, value: str) -> MemoryNote:
        return MemoryNote(
            id="",
            created_at="",
            updated_at="",
            content=Content(raw=value, source_ref=ref, source_type=kind),
            metadata=Metadata(domain="cti", tlp="CLEAR"),
            semantic=Semantic(context="Synthetic exercise"),
            embedding=Embedding(),
        )

    # Seed directly, without constructing a MemoryManager or loading any models.
    source = note(SOURCE, "odysafe_source", "Exercise report for old.example")
    indicator = note(INDICATOR, "odysafe_ioc_note", "Independent observation of old.example")
    with closing(SQLiteBackend(data_dir=directory)) as store:
        store.initialize()
        for entry in (source, indicator):
            store.write_note(entry)
            store.add_entity_mapping("domain", "old.example", entry.id)
        check(
            bool(source.id and indicator.id and source.id != indicator.id), "Missing distinct IDs"
        )

    # An edit first resolves the exact source reference. The store does not enforce uniqueness.
    with closing(SQLiteBackend(data_dir=directory)) as store:
        store.initialize()
        existing = store.get_note_by_source_ref(SOURCE)
        if existing is None or existing.id != source.id:
            raise RuntimeError("Source lookup failed on reopen")
        existing.content.raw = "Exercise report for new.example"
        store.remove_entity_mappings_for_note(existing.id)
        store.add_entity_mapping("domain", "new.example", existing.id)
        store.rewrite_note(existing)

    with closing(SQLiteBackend(data_dir=directory)) as store:
        store.initialize()
        updated = store.get_note_by_id(source.id)
        check(
            updated is not None
            and updated.content == existing.content
            and updated.metadata.domain == "cti"
            and updated.metadata.tlp == "CLEAR",
            "The edit lost content, source reference or metadata",
        )
        check(store.count_notes() == 2, "An edit created a duplicate or lost a note")
        check(
            {n.id for n in store.get_recent_notes(limit=12)} == {source.id, indicator.id},
            "Unexpected recent note IDs",
        )
        check(
            store.get_note_ids_for_entity("domain", "old.example") == [indicator.id],
            "The edit affected another note or left a stale mapping",
        )
        check(
            store.get_note_ids_for_entity("domain", "new.example") == [source.id],
            "The revised source lost its new mapping",
        )
        store.remove_entity_mappings_for_note(source.id)
        check(store.delete_note(source.id), "Could not delete the synthetic source")

    with closing(SQLiteBackend(data_dir=directory)) as store:
        store.initialize()
        check(
            store.get_note_by_source_ref(SOURCE) is None
            and store.get_note_by_id(source.id) is None,
            "Deleted source still returned by lookup",
        )
        check(not store.get_note_ids_for_entity("domain", "new.example"), "Stale source mapping")
        remaining = store.get_note_by_source_ref(INDICATOR)
        check(
            remaining is not None
            and remaining.id == indicator.id
            and remaining.content == indicator.content
            and store.count_notes() == 1,
            "The unrelated indicator changed",
        )
        check(
            store.get_note_ids_for_entity("domain", "old.example") == [indicator.id],
            "The unrelated indicator lost its mapping",
        )

    sys.stdout.write(
        f"ZettelForge {__version__} | SQLite | synthetic notes\n"
        f"PASS  {SOURCE} retained its ID across an edit and reopen.\n"
        f"PASS  After deleting the source, {INDICATOR} and its mapping remained.\n"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        os.environ.update(
            AMEM_DATA_DIR=folder,
            ZETTELFORGE_DATA_DIR=folder,
            HF_HUB_OFFLINE="1",
            ZETTELFORGE_LOG_LEVEL="WARNING",
        )
        try:
            exercise(Path(folder))
        finally:
            logging.shutdown()  # Release the temporary log files on Windows.
