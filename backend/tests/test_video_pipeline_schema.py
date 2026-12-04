"""Video-source, asset, job, and retry-history schema coverage."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import BigInteger, CheckConstraint, Numeric
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    Incident,
    Organisation,
    ProcessingJob,
    Site,
    User,
    VideoAsset,
    VideoSource,
)
from app.repositories.incidents import ProcessingJobRepository
from app.services.jobs import JobService
from app.workers.video import VideoJobWorker


@pytest.fixture
def pipeline_app(app):
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def create_site(app):
    with app.app_context():
        organisation = Organisation(name=f"Pipeline {uuid4()}")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Test site")
        db.session.add(site)
        db.session.commit()
        return site.id, organisation.id


def test_video_source_and_queued_statuses_have_defaults(pipeline_app) -> None:
    site_id, _org_id = create_site(pipeline_app)
    with pipeline_app.app_context():
        source = VideoSource(
            site_id=site_id, label="Upload", type="file", protocol="upload"
        )
        asset = VideoAsset(
            site_id=site_id,
            filename=f"{uuid4()}.mp4",
            storage_key=f"{uuid4()}/original.mp4",
            size_bytes=1,
        )
        db.session.add_all([source, asset])
        db.session.flush()
        job = ProcessingJob(video_asset_id=asset.id)
        db.session.add(job)
        db.session.commit()

        assert source.status == "planned"
        assert asset.status == "queued"
        assert job.status == "queued"
        assert job.progress_pct == 0
        assert source.__table__.c.status.server_default is not None
        assert asset.__table__.c.status.server_default is not None
        assert job.__table__.c.status.server_default is not None
        assert ProcessingJob.__table__.c.warnings_json.nullable
        assert {
            "ix_video_assets_site_id",
            "ix_video_assets_status",
            "ix_video_assets_source_id",
        }.issubset({index.name for index in VideoAsset.__table__.indexes})
        assert {
            "ix_processing_jobs_status",
            "ix_processing_jobs_video_asset_id",
            "ix_processing_jobs_queued_at",
        }.issubset({index.name for index in ProcessingJob.__table__.indexes})


def test_asset_size_is_positive_bigint_and_pipeline_statuses_are_checked(
    pipeline_app,
) -> None:
    site_id, _org_id = create_site(pipeline_app)
    assert isinstance(VideoAsset.__table__.c.size_bytes.type, BigInteger)
    assert isinstance(VideoAsset.__table__.c.duration_s.type, Numeric)
    assert any(
        isinstance(constraint, CheckConstraint)
        and constraint.name == "ck_video_assets_size_positive"
        for constraint in VideoAsset.__table__.constraints
    )
    for model, constraint_name in (
        (VideoSource, "source_status"),
        (VideoAsset, "video_asset_status"),
        (ProcessingJob, "processing_job_status"),
    ):
        assert any(
            isinstance(constraint, CheckConstraint)
            and constraint.name == constraint_name
            for constraint in model.__table__.constraints
        )

    with pipeline_app.app_context():
        db.session.add(VideoAsset(
            site_id=site_id,
            filename=f"{uuid4()}.mp4",
            storage_key=f"{uuid4()}/original.mp4",
            size_bytes=0,
            status="queued",
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_manual_retry_creates_a_new_job_and_keeps_failed_job_history(
    pipeline_app,
) -> None:
    site_id, org_id = create_site(pipeline_app)
    with pipeline_app.app_context():
        user = User(
            org_id=org_id,
            email=f"operator-{uuid4()}@example.test",
            password_hash="test-hash",
            role="operator",
        )
        asset = VideoAsset(
            site_id=site_id,
            filename=f"{uuid4()}.mp4",
            storage_key=f"{uuid4()}/original.mp4",
            size_bytes=1,
            status="failed",
        )
        db.session.add_all([user, asset])
        db.session.flush()
        old_job = ProcessingJob(
            video_asset_id=asset.id,
            status="failed",
            attempts=3,
            error_code="unreadable_video",
            warnings_json=["partial_detector_errors"],
            queued_at=datetime.now(timezone.utc) - timedelta(days=1),
            completed_at=datetime.now(timezone.utc),
        )
        db.session.add(old_job)
        db.session.commit()

        retry = JobService(db.session).retry(
            user, {site_id}, old_job.id, "127.0.0.1"
        )

        assert retry.id != old_job.id
        assert retry.status == "queued"
        assert retry.attempts == 0
        assert retry.requested_by_user_id == user.id
        assert old_job.status == "failed"
        assert old_job.attempts == 3
        assert old_job.error_code == "unreadable_video"
        assert old_job.completed_at is not None
        assert asset.status == "queued"

        history = ProcessingJobRepository(db.session).for_video_asset(
            asset.id, {site_id}
        )
        assert [item.id for item in history] == [retry.id, old_job.id]


def test_terminal_failed_worker_job_does_not_create_incidents(pipeline_app) -> None:
    site_id, org_id = create_site(pipeline_app)
    with pipeline_app.app_context():
        user = User(
            org_id=org_id,
            email=f"operator-{uuid4()}@example.test",
            password_hash="test-hash",
            role="operator",
        )
        asset = VideoAsset(
            site_id=site_id,
            filename=f"{uuid4()}.mp4",
            storage_key=f"{uuid4()}/missing.mp4",
            size_bytes=1,
            status="queued",
        )
        db.session.add_all([user, asset])
        db.session.flush()
        job = ProcessingJob(
            video_asset_id=asset.id,
            requested_by_user_id=user.id,
        )
        db.session.add(job)
        db.session.commit()

        worker = VideoJobWorker(
            db.session,
            pipeline_app.extensions["evidence_storage"],
            max_attempts=1,
            worker_id=f"test-worker-{uuid4()}",
        )
        assert worker.run_once()

        db.session.refresh(job)
        db.session.refresh(asset)
        assert job.status == "failed"
        assert asset.status == "failed"
        assert db.session.query(Incident).count() == 0
