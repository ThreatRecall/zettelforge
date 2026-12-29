# ruff: noqa: S101
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing

import lancedb
import pytest

from zettelforge.doctor import FAIL, PASS, WARN, main, run_checks


def _seed_store(data_dir, count):
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data_dir / "zettelforge.db")
    conn.execute("CREATE TABLE notes (id TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO notes (id) VALUES (?)", [(f"note_{i}",) for i in range(count)])
    conn.commit()
    conn.close()


def _seed_index(data_dir, count):
    db = lancedb.connect(str(data_dir / "vectordb"))
    db.create_table("notes_cti", data=[{"id": f"v{i}"} for i in range(count)])


@pytest.fixture(autouse=True)
def mock_provider(monkeypatch):
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "mock")


def test_fresh_data_dir_warns_without_failing(tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    # Exactly one status line per check, in a stable order.
    assert out.count("\n") == 4
    assert "[PASS] config:" in out
    assert "[WARN] storage:" in out
    assert str(tmp_path / "zettelforge.db") in out
    assert "[PASS] index:" in out
    assert "[WARN] embedding:" in out
    assert "[FAIL]" not in out
    # Read-only: a fresh directory must stay fresh.
    assert not (tmp_path / "zettelforge.db").exists()
    assert not (tmp_path / "vectordb").exists()


def test_mock_provider_embedding_is_a_warning(tmp_path):
    checks = {check.name: check for check in run_checks(tmp_path)}
    assert checks["embedding"].status == WARN
    assert "mock" in checks["embedding"].detail
    assert "not semantic" in checks["embedding"].detail


def test_index_drift_against_sqlite_fails(tmp_path):
    _seed_store(tmp_path, 3)
    _seed_index(tmp_path, 2)
    checks = {check.name: check for check in run_checks(tmp_path)}
    assert checks["storage"].status == PASS
    assert checks["index"].status == FAIL
    assert "storage=3" in checks["index"].detail
    assert "index=2" in checks["index"].detail
    assert "rebuild_index" in checks["index"].hint
    assert main(["--data-dir", str(tmp_path)]) == 1


def test_missing_index_with_stored_notes_fails(tmp_path):
    _seed_store(tmp_path, 5)
    checks = {check.name: check for check in run_checks(tmp_path)}
    assert checks["index"].status == FAIL
    assert "rebuild_index" in checks["index"].hint
    assert main(["--data-dir", str(tmp_path)]) == 1


def test_in_sync_store_and_index_pass(tmp_path, capsys):
    _seed_store(tmp_path, 2)
    _seed_index(tmp_path, 2)
    assert main(["--data-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "[PASS] storage:" in out
    assert "[PASS] index:" in out
    assert "[FAIL]" not in out


def test_unsupported_provider_fails_config_and_embedding(tmp_path, monkeypatch):
    monkeypatch.setenv("ZETTELFORGE_EMBEDDING_PROVIDER", "bogus")
    checks = {check.name: check for check in run_checks(tmp_path)}
    assert checks["config"].status == FAIL
    assert "embedding.provider" in checks["config"].hint
    assert "ZETTELFORGE_EMBEDDING_PROVIDER" in checks["config"].hint
    assert checks["embedding"].status == FAIL
    assert "ZETTELFORGE_EMBEDDING_PROVIDER" in checks["embedding"].hint
    assert main(["--data-dir", str(tmp_path)]) == 1


def test_json_report_shape(tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["data_dir"] == str(tmp_path)
    assert [check["name"] for check in report["checks"]] == [
        "config",
        "storage",
        "index",
        "embedding",
    ]
    for check in report["checks"]:
        assert set(check) == {"name", "status", "detail", "hint"}
        assert check["status"] in (PASS, WARN, FAIL)


def test_json_report_ok_false_on_failure(tmp_path, capsys):
    _seed_store(tmp_path, 4)
    _seed_index(tmp_path, 1)
    assert main(["--data-dir", str(tmp_path), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    index = next(c for c in report["checks"] if c["name"] == "index")
    assert index["status"] == FAIL
    assert "storage=4" in index["detail"]
    assert "index=1" in index["detail"]


def test_doctor_reads_checkpointed_wal_without_creating_sidecars(tmp_path):
    _seed_store(tmp_path, 2)
    _seed_index(tmp_path, 2)
    db_path = tmp_path / "zettelforge.db"
    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    before = set(tmp_path.iterdir())
    assert not any(path.name.endswith(("-wal", "-shm")) for path in before)

    checks = {check.name: check for check in run_checks(tmp_path)}

    assert checks["storage"].status == PASS
    assert checks["index"].status == PASS
    assert set(tmp_path.iterdir()) == before


def test_doctor_cli_does_not_create_log_directory(tmp_path):
    data_dir = tmp_path / "unused"
    result = subprocess.run(
        [sys.executable, "-m", "zettelforge.doctor", "--json"],
        env={**os.environ, "AMEM_DATA_DIR": str(data_dir)},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert json.loads(result.stdout)["ok"]
    assert not data_dir.exists()
