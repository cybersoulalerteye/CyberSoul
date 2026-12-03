"""Verified SQLite backup and restore commands for pilot operations."""

import argparse
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def _integrity_check(path: Path) -> None:
    with closing(sqlite3.connect(
        f"file:{path.resolve().as_posix()}?mode=ro", uri=True,
    )) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
    if result is None or result[0] != "ok":
        raise RuntimeError(f"SQLite integrity check failed for {path}")


def backup(database: Path, directory: Path) -> Path:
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
        return destination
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
    backup_parser = commands.add_parser("backup")
    backup_parser.add_argument("--database", type=Path, required=True)
    backup_parser.add_argument("--directory", type=Path, default=Path("backups"))
    restore_parser = commands.add_parser("restore")
    restore_parser.add_argument("--backup", type=Path, required=True)
    restore_parser.add_argument("--database", type=Path, required=True)
    restore_parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    if args.command == "backup":
        print(backup(args.database, args.directory))
    else:
        restore(args.backup, args.database, overwrite=args.overwrite)
        print(f"Restored and verified {args.database}")


if __name__ == "__main__":
    main()
