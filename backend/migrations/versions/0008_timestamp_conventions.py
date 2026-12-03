"""Enforce created_at and updated_at conventions on mutable data.

Revision ID: 0008_timestamp_conventions
Revises: 0007_operational_hardening
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0008_timestamp_conventions"
down_revision = "0007_operational_hardening"
branch_labels = None
depends_on = None

_TIMESTAMP = sa.DateTime(timezone=True)


def _add_and_backfill(table: str, values: dict[str, str]) -> None:
    with op.batch_alter_table(table) as batch_op:
        for column in values:
            batch_op.add_column(sa.Column(column, _TIMESTAMP, nullable=True))

    assignments = ", ".join(f"{column} = {expression}" for column, expression in values.items())
    op.execute(sa.text(f"UPDATE {table} SET {assignments}"))

    with op.batch_alter_table(table) as batch_op:
        for column in values:
            batch_op.alter_column(
                column,
                existing_type=_TIMESTAMP,
                existing_nullable=True,
                nullable=False,
            )


def upgrade() -> None:
    with op.batch_alter_table("user_sites") as batch_op:
        batch_op.alter_column(
            "assigned_at",
            new_column_name="created_at",
            existing_type=_TIMESTAMP,
            existing_nullable=False,
        )

    for table in ("organisations", "users", "sites", "video_sources", "video_assets"):
        _add_and_backfill(table, {"updated_at": "created_at"})

    _add_and_backfill(
        "processing_jobs",
        {
            "created_at": "queued_at",
            "updated_at": "COALESCE(completed_at, started_at, queued_at)",
        },
    )
    _add_and_backfill("worker_heartbeats", {
        "created_at": "last_seen",
        "updated_at": "last_seen",
    })
    _add_and_backfill("worker_tasks", {"updated_at": "created_at"})
    _add_and_backfill(
        "evidence_deletion_requests",
        {
            "created_at": "requested_at",
            "updated_at": "COALESCE(completed_at, reviewed_at, requested_at)",
        },
    )

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS audit_logs_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_logs_no_delete")
        op.execute(
            "CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs "
            "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
        )
        op.execute(
            "CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs "
            "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
        )
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_logs_immutable ON audit_logs")
        op.execute(
            "CREATE TRIGGER audit_logs_immutable BEFORE UPDATE OR DELETE "
            "ON audit_logs FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation()"
        )


def downgrade() -> None:
    for table, columns in (
        ("evidence_deletion_requests", ("updated_at", "created_at")),
        ("worker_tasks", ("updated_at",)),
        ("worker_heartbeats", ("updated_at", "created_at")),
        ("processing_jobs", ("updated_at", "created_at")),
        ("video_assets", ("updated_at",)),
        ("video_sources", ("updated_at",)),
        ("sites", ("updated_at",)),
        ("users", ("updated_at",)),
        ("organisations", ("updated_at",)),
    ):
        with op.batch_alter_table(table) as batch_op:
            for column in columns:
                batch_op.drop_column(column)

    with op.batch_alter_table("user_sites") as batch_op:
        batch_op.alter_column(
            "created_at",
            new_column_name="assigned_at",
            existing_type=_TIMESTAMP,
            existing_nullable=False,
        )
