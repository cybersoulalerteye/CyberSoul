"""Add deduplication and related incident metadata.

Revision ID: 0003_incident_lifecycle
Revises: 0002_auth_scope
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0003_incident_lifecycle"
down_revision = "0002_auth_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("incidents", sa.Column("dedupe_key", sa.String(length=255), nullable=True))
    op.add_column(
        "incidents",
        sa.Column("related_ids_json", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.create_index("ix_incidents_dedupe_key", "incidents", ["dedupe_key"], unique=True)
    with op.batch_alter_table("incidents") as batch_op:
        batch_op.alter_column(
            "related_ids_json",
            existing_type=sa.JSON(),
            existing_nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    op.drop_index("ix_incidents_dedupe_key", table_name="incidents")
    op.drop_column("incidents", "related_ids_json")
    op.drop_column("incidents", "dedupe_key")
