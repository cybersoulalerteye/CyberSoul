"""Opaque cursor helpers for stable created_at/id pagination."""

import base64
from datetime import datetime
import json
from uuid import UUID


def encode_cursor(created_at: datetime, row_id: UUID | int) -> str:
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("Cursor timestamps must be timezone-aware.")
    payload = json.dumps(
        [created_at.isoformat(), str(row_id)], separators=(",", ":")
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = base64.b64decode(padded, altchars=b"-_", validate=True)
        decoded = json.loads(payload)
        if (
            not isinstance(decoded, list)
            or len(decoded) != 2
            or not isinstance(decoded[0], str)
            or not isinstance(decoded[1], str)
            or not decoded[1]
        ):
            raise ValueError
        created_at = datetime.fromisoformat(decoded[0])
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise ValueError
        return created_at, decoded[1]
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Cursor is malformed or unsupported.") from exc


def decode_incident_cursor(cursor: str) -> tuple[datetime, UUID]:
    created_at, row_id = decode_cursor(cursor)
    try:
        return created_at, UUID(row_id)
    except ValueError as exc:
        raise ValueError("Incident cursor identifier is invalid.") from exc


def decode_audit_cursor(cursor: str) -> tuple[datetime, int]:
    created_at, row_id = decode_cursor(cursor)
    try:
        audit_id = int(row_id)
    except ValueError as exc:
        raise ValueError("Audit cursor identifier is invalid.") from exc
    if audit_id < 1:
        raise ValueError("Audit cursor identifier is invalid.")
    return created_at, audit_id
