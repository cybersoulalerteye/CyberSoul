"""Persist backup and restore-test timestamps outside the database being backed up."""

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class BackupStatus:
    last_backup_at: datetime | None = None
    backup_engine: str | None = None
    last_media_backup_at: datetime | None = None
    last_restore_test_at: date | None = None


def _parse_timestamp(value: object, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise RuntimeError(f"Backup status field {field} must be an ISO timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise RuntimeError(
            f"Backup status field {field} must be an ISO timestamp."
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RuntimeError(f"Backup status field {field} must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _parse_date(value: object, field: str) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise RuntimeError(f"Backup status field {field} must be an ISO date.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise RuntimeError(f"Backup status field {field} must be an ISO date.") from exc


def read_backup_status(path: Path) -> BackupStatus:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return BackupStatus()
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Backup status file is invalid: {path}") from exc

    if not isinstance(payload, dict):
        raise RuntimeError(f"Backup status file must contain a JSON object: {path}")
    backup_engine = payload.get("backup_engine")
    if backup_engine not in {None, "sqlite", "postgresql"}:
        raise RuntimeError("Backup status field backup_engine is unsupported.")
    last_backup_at = _parse_timestamp(payload.get("last_backup_at"), "last_backup_at")
    if last_backup_at is None and backup_engine is not None:
        raise RuntimeError("Backup status engine cannot exist without a backup timestamp.")
    return BackupStatus(
        last_backup_at=last_backup_at,
        backup_engine=backup_engine,
        last_media_backup_at=_parse_timestamp(
            payload.get("last_media_backup_at"), "last_media_backup_at"
        ),
        last_restore_test_at=_parse_date(
            payload.get("last_restore_test_at"), "last_restore_test_at"
        ),
    )


def _write_backup_status(path: Path, status: BackupStatus) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            json.dump(
                {
                    "last_backup_at": (
                        status.last_backup_at.isoformat().replace("+00:00", "Z")
                        if status.last_backup_at else None
                    ),
                    "backup_engine": status.backup_engine,
                    "last_media_backup_at": (
                        status.last_media_backup_at.isoformat().replace("+00:00", "Z")
                        if status.last_media_backup_at else None
                    ),
                    "last_restore_test_at": (
                        status.last_restore_test_at.isoformat()
                        if status.last_restore_test_at else None
                    ),
                },
                handle,
                separators=(",", ":"),
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def record_backup_success(path: Path, engine: str) -> BackupStatus:
    if engine not in {"sqlite", "postgresql"}:
        raise ValueError("Backup engine must be sqlite or postgresql.")
    previous = read_backup_status(path)
    status = BackupStatus(
        last_backup_at=datetime.now(timezone.utc),
        backup_engine=engine,
        last_media_backup_at=previous.last_media_backup_at,
        last_restore_test_at=previous.last_restore_test_at,
    )
    _write_backup_status(path, status)
    return status


def record_media_backup_success(path: Path) -> BackupStatus:
    previous = read_backup_status(path)
    status = BackupStatus(
        last_backup_at=previous.last_backup_at,
        backup_engine=previous.backup_engine,
        last_media_backup_at=datetime.now(timezone.utc),
        last_restore_test_at=previous.last_restore_test_at,
    )
    _write_backup_status(path, status)
    return status


def record_restore_test_success(
    path: Path, tested_on: date | None = None,
) -> BackupStatus:
    previous = read_backup_status(path)
    status = BackupStatus(
        last_backup_at=previous.last_backup_at,
        backup_engine=previous.backup_engine,
        last_media_backup_at=previous.last_media_backup_at,
        last_restore_test_at=tested_on or date.today(),
    )
    _write_backup_status(path, status)
    return status
