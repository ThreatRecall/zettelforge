"""A new process must reconstruct both evidence cutoffs and enforce live access."""

# ruff: noqa: S101

import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from tests.test_decision_history import (
    FRI,
    MON,
    READER,
    TEXT,
    WED,
    Clock,
    fact,
    ids,
    open_store,
    reconcile,
    verdict,
)
from zettelforge.decision_memory import Scope


def _write_history():
    clock = Clock()
    db = open_store(Path("store"), clock)
    reconcile(db, MON)
    db.record_fact(fact(), source_text=TEXT)
    clock.now = WED
    db.record_decision(verdict(exception_revision_id="f1"))
    clock.now = FRI
    correction = fact("f2", prior_revision_id="f1", valid_until=MON + timedelta(days=1))
    db.record_fact(correction, source_text=TEXT)
    reconcile(db, FRI, tlp="RED")


def test_replay_after_writer_process_exits(tmp_path):
    script = Path(__file__).resolve()
    root = script.parents[1]
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
    env.update(
        PYTHONPATH=os.pathsep.join(map(str, (root / "src", root))),
        HOME=str(tmp_path),
        USERPROFILE=str(tmp_path),
        AMEM_DATA_DIR=str(tmp_path / "data"),
        ZETTELFORGE_TELEMETRY_DIR=str(tmp_path / "telemetry"),
        ZETTELFORGE_EMBEDDING_PROVIDER="mock",
        ZETTELFORGE_LLM_PROVIDER="mock",
        ZETTELFORGE_BACKEND="sqlite",
        HF_HUB_OFFLINE="1",
    )
    subprocess.run(  # noqa: S603 - this test file, executed by the active Python interpreter
        [sys.executable, str(script)], cwd=tmp_path, env=env, check=True, timeout=90
    )

    db = open_store(tmp_path / "store", Clock(FRI))
    authorized = Scope(domain="ops", max_tlp="RED")
    original = db.replay("case", authorized, valid_at=WED, known_at=WED)
    corrected = db.replay("case", authorized, valid_at=WED, known_at=FRI)
    assert original["decision"] == corrected["decision"]
    assert original["decision"]["rationale"] == verdict().rationale
    assert ids(original["current_evidence"]) == ["f1"]
    assert not original["needs_review"]
    assert ids(corrected["evidence"]) == ["f1"]
    assert corrected["evidence"][0]["quote"] == "Résumé"
    assert not corrected["current_evidence"]
    assert corrected["needs_review"] and "corrected" in corrected["reasons"]
    assert db.replay("case", READER, known_at=WED) is None
    assert not db.facts(READER, valid_at=WED, known_at=WED)


if __name__ == "__main__":
    _write_history()
