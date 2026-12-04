"""SQLite operational backup/restore coverage."""

import sqlite3
import subprocess
from pathlib import Path

import pytest

from app.services.backup_status import (
    read_backup_status,
    record_restore_test_success,
)
from scripts.database_backup import backup, backup_postgres, restore


def test_backup_and_restore_use_integrity_checked_sqlite_copies(tmp_path: Path) -> None:
    database = tmp_path / "source.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('restored')")

    status_file = tmp_path / "backup-status.json"
    backup_file = backup(database, tmp_path / "backups", status_file=status_file)
    restored = tmp_path / "restore" / "restored.sqlite3"
    restore(backup_file, restored, overwrite=False)

    status = read_backup_status(status_file)
    assert status.last_backup_at is not None
    assert status.backup_engine == "sqlite"
    assert status.last_restore_test_at is None

    with sqlite3.connect(restored) as connection:
        assert connection.execute("SELECT value FROM sample").fetchone()[0] == "restored"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    with pytest.raises(FileExistsError, match="--overwrite"):
        restore(backup_file, restored, overwrite=False)


def test_restore_rejects_a_corrupt_backup_without_creating_database(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.sqlite3"
    corrupt.write_bytes(b"not a sqlite database")
    destination = tmp_path / "restored.sqlite3"

    with pytest.raises(sqlite3.DatabaseError):
        restore(corrupt, destination, overwrite=False)

    assert not destination.exists()


def test_restore_test_date_is_recorded_separately_from_restore(tmp_path: Path) -> None:
    status_file = tmp_path / "backup-status.json"
    recorded = record_restore_test_success(status_file)

    assert recorded.last_backup_at is None
    assert recorded.last_restore_test_at is not None
    assert read_backup_status(status_file) == recorded


def test_postgres_backup_is_verified_before_status_is_updated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []

    def run(command, **kwargs):
        calls.append(command[0])
        if command[0] == "pg_dump":
            Path(command[command.index("--file") + 1]).write_bytes(b"verified archive")
        else:
            assert Path(command[-1]).read_bytes() == b"verified archive"

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr(subprocess, "run", run)
    status_file = tmp_path / "backup-status.json"
    backup_file = backup_postgres(tmp_path / "backups", status_file=status_file)

    status = read_backup_status(status_file)
    assert backup_file.is_file()
    assert calls == ["pg_dump", "pg_restore"]
    assert status.last_backup_at is not None
    assert status.backup_engine == "postgresql"


def test_failed_postgres_backup_does_not_record_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args, **_kwargs):
        raise subprocess.CalledProcessError(1, ["pg_dump"])

    monkeypatch.setattr(subprocess, "run", fail)
    status_file = tmp_path / "backup-status.json"

    with pytest.raises(RuntimeError, match="backup or archive verification failed"):
        backup_postgres(tmp_path / "backups", status_file=status_file)

    assert not status_file.exists()
