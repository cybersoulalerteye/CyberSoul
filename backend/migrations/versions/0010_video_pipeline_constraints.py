"""Add video-pipeline defaults, indexes, and portable constraints.

Revision ID: 0010_video_pipeline_constraints
Revises: 0009_core_identity_schema
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010_video_pipeline_constraints"
down_revision = "0009_core_identity_schema"
branch_labels = None
depends_on = None


def _validate_asset_sizes() -> None:
    invalid_count = op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM video_assets WHERE size_bytes <= 0"
    )).scalar_one()
    if invalid_count:
        raise RuntimeError(
            f"Cannot require positive video sizes: resolve {invalid_count} "
            "zero-byte asset(s) first"
        )


def _upgrade_warnings_json(dialect: str) -> None:
    if dialect == "postgresql":
        op.alter_column(
            "processing_jobs", "warnings_json",
            existing_type=sa.JSON(),
            server_default=None,
        )
        op.alter_column(
            "processing_jobs", "warnings_json",
            existing_type=sa.JSON(),
            type_=postgresql.JSONB(),
            postgresql_using="warnings_json::jsonb",
        )
        op.alter_column(
            "processing_jobs", "warnings_json",
            existing_type=postgresql.JSONB(),
            nullable=True,
            server_default=sa.text("'[]'::jsonb"),
        )
    elif dialect == "sqlite":
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.alter_column(
                "warnings_json",
                existing_type=sa.JSON(),
                existing_nullable=False,
                nullable=True,
            )
    else:
        raise RuntimeError(f"Unsupported migration dialect: {dialect}")


def _downgrade_warnings_json(dialect: str) -> None:
    if dialect == "postgresql":
        op.execute(
            "UPDATE processing_jobs SET warnings_json = '[]'::jsonb "
            "WHERE warnings_json IS NULL"
        )
        op.alter_column(
            "processing_jobs", "warnings_json",
            existing_type=postgresql.JSONB(),
            server_default=None,
        )
        op.alter_column(
            "processing_jobs", "warnings_json",
            existing_type=postgresql.JSONB(),
            type_=sa.JSON(),
            postgresql_using="warnings_json::json",
        )
        op.alter_column(
            "processing_jobs", "warnings_json",
            existing_type=sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        )
    elif dialect == "sqlite":
        op.execute(
            "UPDATE processing_jobs SET warnings_json = '[]' "
            "WHERE warnings_json IS NULL"
        )
        with op.batch_alter_table("processing_jobs") as batch_op:
            batch_op.alter_column(
                "warnings_json",
                existing_type=sa.JSON(),
                existing_nullable=True,
                nullable=False,
            )
    else:
        raise RuntimeError(f"Unsupported migration dialect: {dialect}")


def upgrade() -> None:
    _validate_asset_sizes()
    dialect = op.get_bind().dialect.name

    with op.batch_alter_table("video_sources") as batch_op:
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=11),
            existing_nullable=False,
            server_default="planned",
        )

    with op.batch_alter_table("video_assets") as batch_op:
        batch_op.drop_constraint("ck_video_assets_size_nonnegative", type_="check")
        batch_op.alter_column(
            "size_bytes",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "duration_s",
            existing_type=sa.Float(),
            type_=sa.Numeric(),
            existing_nullable=True,
            postgresql_using="duration_s::numeric",
        )
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=10),
            existing_nullable=False,
            server_default="queued",
        )
        batch_op.create_check_constraint(
            "ck_video_assets_size_positive", "size_bytes > 0"
        )

    with op.batch_alter_table("processing_jobs") as batch_op:
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=10),
            existing_nullable=False,
            server_default="queued",
        )
        batch_op.alter_column(
            "progress_pct",
            existing_type=sa.Integer(),
            existing_nullable=False,
            server_default="0",
        )

    _upgrade_warnings_json(dialect)

    op.create_index("ix_video_assets_status", "video_assets", ["status"])
    op.create_index("ix_processing_jobs_status", "processing_jobs", ["status"])
    op.create_index("ix_processing_jobs_queued_at", "processing_jobs", ["queued_at"])


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    op.drop_index("ix_processing_jobs_queued_at", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_status", table_name="processing_jobs")
    op.drop_index("ix_video_assets_status", table_name="video_assets")

    with op.batch_alter_table("video_sources") as batch_op:
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=11),
            existing_nullable=False,
            server_default=None,
        )

    with op.batch_alter_table("video_assets") as batch_op:
        batch_op.drop_constraint("ck_video_assets_size_positive", type_="check")
        batch_op.alter_column(
            "size_bytes",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch_op.alter_column(
            "duration_s",
            existing_type=sa.Numeric(),
            type_=sa.Float(),
            existing_nullable=True,
            postgresql_using="duration_s::double precision",
        )
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=10),
            existing_nullable=False,
            server_default=None,
        )
        batch_op.create_check_constraint(
            "ck_video_assets_size_nonnegative", "size_bytes >= 0"
        )

    _downgrade_warnings_json(dialect)

    with op.batch_alter_table("processing_jobs") as batch_op:
        batch_op.alter_column(
            "status",
            existing_type=sa.String(length=10),
            existing_nullable=False,
            server_default=None,
        )
        batch_op.alter_column(
            "progress_pct",
            existing_type=sa.Integer(),
            existing_nullable=False,
            server_default=None,
        )
