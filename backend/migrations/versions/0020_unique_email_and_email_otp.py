"""Enforce globally unique user email and add OTP verification state.

Revision ID: 0020_unique_email_and_email_otp
Revises: 0019_user_google_identity
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "0020_unique_email_and_email_otp"
down_revision = "0019_user_google_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column("users", sa.Column("verification_code_hash", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("verification_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("verification_sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "users",
        sa.Column("verification_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "uq_users_lower_email", "users", [sa.text("lower(email)")], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_users_lower_email", table_name="users")
    op.drop_column("users", "verification_attempts")
    op.drop_column("users", "verification_sent_at")
    op.drop_column("users", "verification_expires_at")
    op.drop_column("users", "verification_code_hash")
    op.drop_column("users", "email_verified")
