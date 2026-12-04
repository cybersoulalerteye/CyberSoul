"""Prevent hard deletion of operational incidents.

Revision ID: 0015_protect_incident_deletion
Revises: 0014_audit_log_hardening
Create Date: 2026-12-04
"""

from alembic import op

revision = "0015_protect_incident_deletion"
down_revision = "0014_audit_log_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(
            "CREATE TRIGGER incidents_no_delete BEFORE DELETE ON incidents "
            "BEGIN SELECT RAISE(ABORT, 'incidents must be closed, not deleted'); END"
        )
    elif dialect == "postgresql":
        op.execute(
            "CREATE OR REPLACE FUNCTION reject_incident_deletion() "
            "RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION "
            "'incidents must be closed, not deleted'; END; $$"
        )
        op.execute(
            "CREATE TRIGGER incidents_no_delete BEFORE DELETE ON incidents "
            "FOR EACH ROW EXECUTE FUNCTION reject_incident_deletion()"
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS incidents_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS incidents_no_delete ON incidents")
        op.execute("DROP FUNCTION IF EXISTS reject_incident_deletion()")
