"""Record model provenance for jobs and incidents.

Revision ID: 0018_model_provenance
Revises: 0017_video_asset_notes
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0018_model_provenance"
down_revision = "0017_video_asset_notes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "processing_jobs",
        sa.Column(
            "model_id", sa.String(length=120), nullable=False,
            server_default="unknown-legacy-v1",
        ),
    )
    op.create_index("ix_processing_jobs_model_id", "processing_jobs", ["model_id"])
    with op.batch_alter_table("incidents") as batch:
        batch.add_column(sa.Column("processing_job_id", sa.Uuid(), nullable=True))
        batch.add_column(
            sa.Column(
                "model_id", sa.String(length=120), nullable=False,
                server_default="unknown-legacy-v1",
            )
        )
        batch.create_index("ix_incidents_processing_job_id", ["processing_job_id"])
        batch.create_index("ix_incidents_model_id", ["model_id"])
        batch.create_foreign_key(
            "fk_incidents_processing_job_id_processing_jobs",
            "processing_jobs", ["processing_job_id"], ["id"], ondelete="RESTRICT",
        )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite batch mode rebuilds the table and removes attached triggers.
        op.execute(
            "CREATE TRIGGER incidents_no_delete BEFORE DELETE ON incidents "
            "BEGIN SELECT RAISE(ABORT, 'incidents must be closed, not deleted'); END"
        )
    incidents = sa.table(
        "incidents",
        sa.column("id", sa.Uuid()),
        sa.column("video_asset_id", sa.Uuid()),
        sa.column("processing_job_id", sa.Uuid()),
        sa.column("model_id", sa.String()),
    )
    jobs = sa.table(
        "processing_jobs",
        sa.column("id", sa.Uuid()),
        sa.column("video_asset_id", sa.Uuid()),
        sa.column("model_id", sa.String()),
        sa.column("status", sa.String()),
        sa.column("completed_at", sa.DateTime(timezone=True)),
    )
    for incident_id, asset_id in bind.execute(
        sa.select(incidents.c.id, incidents.c.video_asset_id).where(
            incidents.c.video_asset_id.is_not(None)
        )
    ):
        job = bind.execute(
            sa.select(jobs.c.id, jobs.c.model_id)
            .where(jobs.c.video_asset_id == asset_id, jobs.c.status == "completed")
            .order_by(jobs.c.completed_at.desc().nullslast(), jobs.c.id.desc())
            .limit(1)
        ).first()
        if job:
            bind.execute(
                incidents.update().where(incidents.c.id == incident_id).values(
                    processing_job_id=job.id, model_id=job.model_id
                )
            )


def downgrade() -> None:
    with op.batch_alter_table("incidents") as batch:
        batch.drop_constraint(
            "fk_incidents_processing_job_id_processing_jobs", type_="foreignkey"
        )
        batch.drop_index("ix_incidents_model_id")
        batch.drop_index("ix_incidents_processing_job_id")
        batch.drop_column("model_id")
        batch.drop_column("processing_job_id")
    op.drop_index("ix_processing_jobs_model_id", table_name="processing_jobs")
    op.drop_column("processing_jobs", "model_id")
    if op.get_bind().dialect.name == "sqlite":
        op.execute(
            "CREATE TRIGGER incidents_no_delete BEFORE DELETE ON incidents "
            "BEGIN SELECT RAISE(ABORT, 'incidents must be closed, not deleted'); END"
        )
