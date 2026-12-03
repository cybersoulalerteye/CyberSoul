"""Add retry state and worker heartbeats for video processing.

Revision ID: 0006_worker_processing
Revises: 0005_rule_tenancy
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0006_worker_processing"
down_revision = "0005_rule_tenancy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("processing_jobs", sa.Column(
        "attempts", sa.Integer(), nullable=False, server_default="0"
    ))
    op.add_column("processing_jobs", sa.Column(
        "warnings_json", sa.JSON(), nullable=False, server_default="[]"
    ))
    op.add_column("processing_jobs", sa.Column(
        "requested_by_user_id", sa.Uuid(),
        sa.ForeignKey("users.id", name="fk_processing_jobs_requested_by_user_id_users", ondelete="SET NULL"),
        nullable=True,
    ))
    op.create_index("ix_processing_jobs_requested_by_user_id", "processing_jobs", ["requested_by_user_id"])

    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(length=200), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active_job_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["active_job_id"], ["processing_jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("worker_id"),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeats")
    op.drop_index("ix_processing_jobs_requested_by_user_id", table_name="processing_jobs")
    op.drop_column("processing_jobs", "requested_by_user_id")
    op.drop_column("processing_jobs", "warnings_json")
    op.drop_column("processing_jobs", "attempts")
