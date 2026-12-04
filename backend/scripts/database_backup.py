"""Verified SQLite/PostgreSQL database backup and restore commands."""

import argparse
import os
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from app.services.backup_status import (
    record_backup_success,
    record_restore_test_success,
)


def _integrity_check(path: Path) -> None:
    with closing(sqlite3.connect(
        f"file:{path.resolve().as_posix()}?mode=ro", uri=True,
    )) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
    if result is None or result[0] != "ok":
        raise RuntimeError(f"SQLite integrity check failed for {path}")


def backup(
    database: Path, directory: Path, *, status_file: Path | None = None,
) -> Path:
    if not database.is_file():
        raise FileNotFoundError(f"SQLite database does not exist: {database}")
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = directory / f"alerteye-{timestamp}.sqlite3"
    temporary = destination.with_suffix(".sqlite3.tmp")
    try:
        with closing(sqlite3.connect(database)) as source, closing(
            sqlite3.connect(temporary)
        ) as target:
            source.backup(target)
        _integrity_check(temporary)
        temporary.replace(destination)
        if status_file is not None:
            record_backup_success(status_file, "sqlite")
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def backup_postgres(directory: Path, *, status_file: Path | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = directory / f"alerteye-{timestamp}.dump"
    temporary = destination.with_suffix(".dump.tmp")
    try:
        subprocess.run(
            ["pg_dump", "--format=custom", "--file", str(temporary)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            ["pg_restore", "--list", str(temporary)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        temporary.replace(destination)
        if status_file is not None:
            record_backup_success(status_file, "postgresql")
        return destination
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            "PostgreSQL backup or archive verification failed; credentials were not logged."
        ) from exc
    finally:
        temporary.unlink(missing_ok=True)


def restore(backup_file: Path, database: Path, *, overwrite: bool) -> None:
    if not backup_file.is_file():
        raise FileNotFoundError(f"Backup does not exist: {backup_file}")
    _integrity_check(backup_file)
    if database.exists() and not overwrite:
        raise FileExistsError(
            f"Database already exists: {database}; pass --overwrite only after stopping the app"
        )
    database.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=f".{database.name}.restore-", suffix=".tmp", dir=database.parent, delete=False,
    ) as handle:
        temporary = Path(handle.name)
    try:
        with closing(sqlite3.connect(backup_file)) as source, closing(
            sqlite3.connect(temporary)
        ) as target:
            source.backup(target)
        _integrity_check(temporary)
        temporary.replace(database)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    default_status_file = Path(os.environ.get(
        "BACKUP_STATUS_FILE", "instance/backup-status.json"
    ))
    backup_parser = commands.add_parser("backup")
    backup_parser.add_argument("--database", type=Path, required=True)
    backup_parser.add_argument("--directory", type=Path, default=Path("backups"))
    backup_parser.add_argument("--status-file", type=Path, default=default_status_file)
    postgres_parser = commands.add_parser("backup-postgres")
    postgres_parser.add_argument("--directory", type=Path, default=Path("backups"))
    postgres_parser.add_argument(
        "--status-file", type=Path, default=default_status_file
    )
    restore_parser = commands.add_parser("restore")
    restore_parser.add_argument("--backup", type=Path, required=True)
    restore_parser.add_argument("--database", type=Path, required=True)
    restore_parser.add_argument("--overwrite", action="store_true")
    test_parser = commands.add_parser("record-restore-test")
    test_parser.add_argument("--status-file", type=Path, default=default_status_file)
    test_parser.add_argument("--verified", action="store_true", required=True)
    args = parser.parse_args()

    if args.command == "backup":
        print(backup(args.database, args.directory, status_file=args.status_file))
    elif args.command == "backup-postgres":
        print(backup_postgres(args.directory, status_file=args.status_file))
    elif args.command == "restore":
        restore(args.backup, args.database, overwrite=args.overwrite)
        print(f"Restored {args.database}; SQLite integrity check passed.")
    else:
        status = record_restore_test_success(args.status_file)
        print(f"Recorded restore test date {status.last_restore_test_at}")


if __name__ == "__main__":
    main()
