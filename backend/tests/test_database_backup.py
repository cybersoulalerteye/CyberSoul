"""SQLite operational backup/restore coverage."""

import sqlite3
from pathlib import Path

import pytest

from scripts.database_backup import backup, restore


def test_backup_and_restore_use_integrity_checked_sqlite_copies(tmp_path: Path) -> None:
    database = tmp_path / "source.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        connection.execute("INSERT INTO sample VALUES ('restored')")

    backup_file = backup(database, tmp_path / "backups")
    restored = tmp_path / "restore" / "restored.sqlite3"
    restore(backup_file, restored, overwrite=False)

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
