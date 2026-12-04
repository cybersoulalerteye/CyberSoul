"""Constrain audit events and use ordered, append-only identifiers.

Revision ID: 0014_audit_log_hardening
Revises: 0013_rule_versioning
Create Date: 2026-12-04
"""

import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0014_audit_log_hardening"
down_revision = "0013_rule_versioning"
branch_labels = None
depends_on = None

_SYSTEM_AUDIT_ORG_ID = UUID("00000000-0000-0000-0000-000000000001")
_SYSTEM_AUDIT_ORG_NAME = "System Audit Events"
_ACTIONS = (
    "view", "export", "status_change", "assign", "resolve", "delete_request",
    "footage_view", "footage_export", "retention_change", "permission_change",
    "login", "logout", "login_failed", "handover_ack",
)
_OBJECT_TYPES = (
    "incident", "evidence", "user", "rule", "source", "site", "org",
    "handover", "auth",
)
_ACTION_MAP = {
    "admin_bootstrapped": "permission_change",
    "evidence.uploaded": "status_change",
    "evidence.deleted": "delete_request",
    "incident.assigned": "assign",
    "incident.created": "status_change",
    "incident.escalated": "status_change",
    "incident.exported": "export",
    "incident.labeled": "status_change",
    "incident.noted": "status_change",
    "incident.related_linked": "status_change",
    "incident.status_changed": "status_change",
    "login_failure": "login_failed",
    "login_success": "login",
    "password_changed": "permission_change",
    "processing_job.completed": "status_change",
    "processing_job.failed": "status_change",
    "processing_job.queued": "status_change",
    "processing_job.retry_queued": "status_change",
    "processing_job.retry_requested": "status_change",
    "role_changed": "permission_change",
    "rule.created": "permission_change",
    "rule.updated": "permission_change",
    "site_assignments_changed": "permission_change",
    "user_active_changed": "permission_change",
    "user_created": "permission_change",
}
_OBJECT_MAP = {
    "audit_export": "org",
    "evidence_deletion_request": "evidence",
    "incident_export": "incident",
    "processing_job": "evidence",
    "video_asset": "evidence",
}
_SENSITIVE_KEYS = {
    "access_token", "approval_reason", "authorization", "contact",
    "email", "media_path", "note", "password", "password_hash",
    "phone", "public_url", "recipient", "recipient_email",
    "recipient_phone", "reason", "refresh_token", "request_reason",
    "secret", "storage_key", "storage_path", "token", "url",
}
_SENSITIVE_KEY_PARTS = (
    "password", "token", "secret", "storage_path", "storage_key",
    "media_path", "file_path", "public_url", "email", "phone",
    "recipient", "contact", "authorization",
)
_SENSITIVE_TEXT = re.compile(
    r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|\bBearer\s+\S+|https?://\S+|"
    r"(?:[A-Za-z]:[\\/]|/(?:[^/\s]+/)+)\S+",
    re.IGNORECASE,
)


def _create_sqlite_triggers() -> None:
    op.execute(
        "CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs "
        "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs "
        "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
    )


def _create_immutable_trigger(dialect: str) -> None:
    if dialect == "sqlite":
        _create_sqlite_triggers()
    elif dialect == "postgresql":
        op.execute(
            "CREATE OR REPLACE FUNCTION reject_audit_log_mutation() "
            "RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION "
            "'audit_logs is append-only'; END; $$"
        )
        op.execute(
            "CREATE TRIGGER audit_logs_immutable BEFORE UPDATE OR DELETE "
            "ON audit_logs FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation()"
        )


def _ensure_system_audit_organisation() -> None:
    bind = op.get_bind()
    organisations = sa.table(
        "organisations",
        sa.column("id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    existing_name = bind.execute(
        sa.select(organisations.c.name).where(
            organisations.c.id == _SYSTEM_AUDIT_ORG_ID
        )
    ).scalar_one_or_none()
    if existing_name is not None:
        if existing_name != _SYSTEM_AUDIT_ORG_NAME:
            raise RuntimeError(
                "The reserved system audit organisation ID is already in use."
            )
        return
    now = datetime.now(timezone.utc)
    bind.execute(organisations.insert().values(
        id=_SYSTEM_AUDIT_ORG_ID,
        name=_SYSTEM_AUDIT_ORG_NAME,
        created_at=now,
        updated_at=now,
    ))


def _scrub_legacy_value(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            normalized_key = str(key).lower()
            sensitive = (
                normalized_key in _SENSITIVE_KEYS
                or any(part in normalized_key for part in _SENSITIVE_KEY_PARTS)
            )
            if sensitive:
                if normalized_key in {"reason", "request_reason", "approval_reason"}:
                    result[f"{normalized_key}_length"] = (
                        len(item) if isinstance(item, str) else 0
                    )
                continue
            result[key] = _scrub_legacy_value(item)
        return result
    if isinstance(value, list):
        return [_scrub_legacy_value(item) for item in value]
    if isinstance(value, str) and _SENSITIVE_TEXT.search(value):
        return "[redacted]"
    return value


def _scrub_legacy_details(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise RuntimeError("Audit details must be a JSON object or null.")
    return _scrub_legacy_value(value)


def _normalise_action(action: str, details: dict | None) -> tuple[str, dict | None]:
    if action in _ACTIONS:
        return action, details
    normalized = _ACTION_MAP.get(action)
    if normalized is None:
        raise RuntimeError(f"Cannot constrain unsupported audit action: {action}")
    details = dict(details or {})
    if action == "incident.status_changed":
        normalized = "resolve" if details.get("to") == "resolved" else "status_change"
    details.setdefault("legacy_action", action)
    return normalized, details


def _normalise_object_type(
    object_type: str, details: dict | None,
) -> tuple[str, dict | None]:
    if object_type in _OBJECT_TYPES:
        return object_type, details
    normalized = _OBJECT_MAP.get(object_type)
    if normalized is None:
        raise RuntimeError(
            f"Cannot constrain unsupported audit object type: {object_type}"
        )
    details = dict(details or {})
    details.setdefault("legacy_object_type", object_type)
    return normalized, details


def _new_audit_rows() -> list[dict]:
    bind = op.get_bind()
    audit_logs = sa.table(
        "audit_logs",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action", sa.String()),
        sa.column("object_type", sa.String()),
        sa.column("object_id", sa.String()),
        sa.column("details_json", sa.JSON()),
        sa.column("ip", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = bind.execute(sa.select(
        audit_logs.c.org_id,
        audit_logs.c.user_id,
        audit_logs.c.action,
        audit_logs.c.object_type,
        audit_logs.c.object_id,
        audit_logs.c.details_json,
        audit_logs.c.ip,
        audit_logs.c.created_at,
    ).order_by(audit_logs.c.created_at, audit_logs.c.id))
    result = []
    for sequence, row in enumerate(rows, start=1):
        details = _scrub_legacy_details(row.details_json)
        action, details = _normalise_action(row.action, details)
        object_type, details = _normalise_object_type(row.object_type, details)
        result.append({
            "id": sequence,
            "org_id": row.org_id or _SYSTEM_AUDIT_ORG_ID,
            "user_id": row.user_id,
            "action": action,
            "object_type": object_type,
            "object_id": row.object_id,
            "details_json": details,
            "ip": row.ip,
            "created_at": row.created_at,
        })
    return result


def _create_hardened_table(dialect: str, rows: list[dict]) -> None:
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    id_type = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        "audit_logs_new",
        sa.Column("id", id_type, primary_key=True, autoincrement=True, nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("object_type", sa.String(100), nullable=False),
        sa.Column("object_id", sa.String(100), nullable=True),
        sa.Column("details_json", json_type, nullable=True),
        sa.Column("ip", sa.String(45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN (" + ", ".join(f"'{value}'" for value in _ACTIONS) + ")",
            name="ck_audit_logs_action",
        ),
        sa.CheckConstraint(
            "object_type IN (" + ", ".join(f"'{value}'" for value in _OBJECT_TYPES) + ")",
            name="ck_audit_logs_object_type",
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organisations.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
    )
    new_table = sa.table(
        "audit_logs_new",
        sa.column("id", id_type),
        sa.column("org_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action", sa.String(100)),
        sa.column("object_type", sa.String(100)),
        sa.column("object_id", sa.String(100)),
        sa.column("details_json", json_type),
        sa.column("ip", sa.String(45)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    if rows:
        op.get_bind().execute(new_table.insert(), rows)


def _create_indexes() -> None:
    op.create_index(
        "ix_audit_logs_org_created_at", "audit_logs", ["org_id", "created_at"]
    )
    op.create_index(
        "ix_audit_logs_user_created_at", "audit_logs", ["user_id", "created_at"]
    )
    op.create_index(
        "ix_audit_logs_action_created_at", "audit_logs", ["action", "created_at"]
    )
    op.create_index(
        "ix_audit_logs_object", "audit_logs", ["object_type", "object_id"]
    )


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    rows = _new_audit_rows()
    _ensure_system_audit_organisation()
    _create_hardened_table(dialect, rows)
    op.drop_table("audit_logs")
    op.rename_table("audit_logs_new", "audit_logs")
    _create_indexes()
    _create_immutable_trigger(dialect)
    if dialect == "postgresql":
        op.execute(
            "ALTER SEQUENCE audit_logs_new_id_seq RENAME TO audit_logs_id_seq"
        )
        op.execute(sa.text(
            "SELECT setval(pg_get_serial_sequence('audit_logs', 'id'), "
            "COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM audit_logs"
        ))


def _create_legacy_table(dialect: str) -> None:
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    op.create_table(
        "audit_logs_old",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("object_type", sa.String(100), nullable=False),
        sa.Column("object_id", sa.String(100), nullable=False),
        sa.Column("details_json", json_type, nullable=False),
        sa.Column("ip", sa.String(45), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["org_id"], ["organisations.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    previous = sa.table(
        "audit_logs",
        sa.column("id", sa.Integer()),
        sa.column("org_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action", sa.String(100)),
        sa.column("object_type", sa.String(100)),
        sa.column("object_id", sa.String(100)),
        sa.column("details_json", json_type),
        sa.column("ip", sa.String(45)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    restored = sa.table(
        "audit_logs_old",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action", sa.String(100)),
        sa.column("object_type", sa.String(100)),
        sa.column("object_id", sa.String(100)),
        sa.column("details_json", json_type),
        sa.column("ip", sa.String(45)),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = []
    for row in op.get_bind().execute(
        sa.select(previous).order_by(previous.c.created_at, previous.c.id)
    ):
        details = dict(row.details_json or {})
        action = details.pop("legacy_action", row.action)
        object_type = details.pop("legacy_object_type", row.object_type)
        rows.append({
            "id": uuid4(),
            "org_id": None if row.org_id == _SYSTEM_AUDIT_ORG_ID else row.org_id,
            "user_id": row.user_id,
            "action": action,
            "object_type": object_type,
            "object_id": row.object_id or "unknown",
            "details_json": details,
            "ip": row.ip,
            "created_at": row.created_at,
        })
    if rows:
        op.get_bind().execute(restored.insert(), rows)


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    _create_legacy_table(dialect)
    op.drop_table("audit_logs")
    op.rename_table("audit_logs_old", "audit_logs")
    op.create_index("ix_audit_logs_org_id", "audit_logs", ["org_id"])
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"])
    op.create_index("ix_audit_logs_object", "audit_logs", ["object_type", "object_id"])
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])
    _create_immutable_trigger(dialect)
