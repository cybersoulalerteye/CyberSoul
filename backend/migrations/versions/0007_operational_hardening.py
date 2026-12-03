"""Add worker task history and reviewed evidence deletion requests.

Revision ID: 0007_operational_hardening
Revises: 0006_worker_processing
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0007_operational_hardening"
down_revision = "0006_worker_processing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "worker_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_type", sa.String(length=100), nullable=False),
        sa.Column(
            "status",
            sa.Enum("queued", "processing", "completed", "failed", name="worker_task_status",
                    native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_worker_tasks_task_type", "worker_tasks", ["task_type"])

    op.create_table(
        "evidence_deletion_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("video_asset_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("approval_reason", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("pending", "approved", "completed", name="evidence_deletion_status",
                    native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["video_asset_id"], ["video_assets.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_evidence_deletion_requests_video_asset_id",
        "evidence_deletion_requests",
        ["video_asset_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_evidence_deletion_requests_video_asset_id",
        table_name="evidence_deletion_requests",
    )
    op.drop_table("evidence_deletion_requests")
    op.drop_index("ix_worker_tasks_task_type", table_name="worker_tasks")
    op.drop_table("worker_tasks")
