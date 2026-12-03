"""Add site assignments and audit anonymous authentication attempts.

Revision ID: 0002_auth_scope
Revises: 0001_initial
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_auth_scope"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def _create_sqlite_audit_triggers() -> None:
    op.execute(
        "CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs "
        "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
    )


def _create_postgres_audit_trigger() -> None:
    op.execute(
        "CREATE TRIGGER audit_logs_immutable BEFORE UPDATE OR DELETE "
        "ON audit_logs FOR EACH ROW EXECUTE FUNCTION reject_audit_log_mutation()"
    )
    op.execute(
        "CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs "
        "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
    )


def upgrade() -> None:
    op.create_table(
        "user_sites",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"]),
        sa.PrimaryKeyConstraint("user_id", "site_id"),
    )
    op.create_index("ix_user_sites_site_id", "user_sites", ["site_id"])

    with op.batch_alter_table("audit_logs", recreate="always") as batch_op:
        batch_op.alter_column(
            "org_id",
            existing_type=sa.Uuid(),
            nullable=True,
        )

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        _create_sqlite_audit_triggers()
    elif dialect == "postgresql":
        _create_postgres_audit_trigger()


def downgrade() -> None:
    bind = op.get_bind()
    anonymous_auth_events = bind.execute(
        sa.text("SELECT COUNT(*) FROM audit_logs WHERE org_id IS NULL")
    ).scalar_one()
    if anonymous_auth_events:
        raise RuntimeError(
            "Cannot downgrade while anonymous auth audit events have a null org_id"
        )

    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS audit_logs_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_logs_no_delete")

    with op.batch_alter_table("audit_logs", recreate="always") as batch_op:
        batch_op.alter_column(
            "org_id",
            existing_type=sa.Uuid(),
            nullable=False,
        )

    if bind.dialect.name == "sqlite":
        _create_sqlite_audit_triggers()
    elif bind.dialect.name == "postgresql":
        _create_postgres_audit_trigger()

    op.drop_index("ix_user_sites_site_id", table_name="user_sites")
    op.drop_table("user_sites")
