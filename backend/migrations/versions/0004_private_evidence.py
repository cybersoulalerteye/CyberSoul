"""Add private storage keys and soft deletion to uploaded video assets.

Revision ID: 0004_private_evidence
Revises: 0003_incident_lifecycle
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0004_private_evidence"
down_revision = "0003_incident_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("video_assets", sa.Column("storage_key", sa.String(length=500), nullable=True))
    op.add_column("video_assets", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_video_assets_storage_key", "video_assets", ["storage_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_video_assets_storage_key", table_name="video_assets")
    op.drop_column("video_assets", "deleted_at")
    op.drop_column("video_assets", "storage_key")
