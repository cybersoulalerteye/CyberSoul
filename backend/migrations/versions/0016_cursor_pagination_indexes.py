"""Add indexes for stable incident and audit cursor pagination.

Revision ID: 0016_cursor_pagination_indexes
Revises: 0015_protect_incident_deletion
Create Date: 2026-12-08
"""

from alembic import op

revision = "0016_cursor_pagination_indexes"
down_revision = "0015_protect_incident_deletion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_incidents_site_created_id",
        "incidents",
        ["site_id", "created_at", "id"],
    )
    op.create_index(
        "ix_audit_logs_org_created_id",
        "audit_logs",
        ["org_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_audit_logs_org_created_id", table_name="audit_logs")
    op.drop_index("ix_incidents_site_created_id", table_name="incidents")
