"""Store reviewer context on uploaded evidence.

Revision ID: 0017_video_asset_notes
Revises: 0016_cursor_pagination_indexes
Create Date: 2026-12-10
"""

from alembic import op
import sqlalchemy as sa

revision = "0017_video_asset_notes"
down_revision = "0016_cursor_pagination_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("video_assets", sa.Column("notes", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("video_assets", "notes")
