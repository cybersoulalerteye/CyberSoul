"""Store Google identity for database-backed user sign-in.

Revision ID: 0019_user_google_identity
Revises: 0018_model_provenance
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "0019_user_google_identity"
down_revision = "0018_model_provenance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.create_index("uq_users_google_sub", "users", ["google_sub"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_google_sub", table_name="users")
    op.drop_column("users", "google_sub")
