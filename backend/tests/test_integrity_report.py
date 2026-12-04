"""Scheduled data-integrity reporting coverage."""

from datetime import datetime, timezone
from io import BytesIO
from uuid import uuid4

from app import create_app
from app.extensions import db
from app.models import (
    Detection,
    Evidence,
    Incident,
    Organisation,
    ProcessingJob,
    Site,
    VideoAsset,
)
from scripts.integrity_report import build_integrity_report


def test_integrity_report_counts_and_reports_without_deleting_media(tmp_path) -> None:
    app = create_app({
        "FLASK_ENV": "test",
        "TESTING": True,
        "SECRET_KEY": "test-only-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "MEDIA_ROOT": str(tmp_path / "media"),
    })
    with app.app_context():
        db.create_all()
        organisation = Organisation(name="Integrity test")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Integrity site", timezone="UTC")
        db.session.add(site)
        db.session.flush()

        storage = app.extensions["evidence_storage"]
        present_id, missing_id, deleted_id, orphan_id = (uuid4() for _ in range(4))
        present_key = storage.save(
            BytesIO(b"media"), media_id=f"{organisation.id}/{present_id}", suffix="mp4"
        )
        missing_key = storage.save(
            BytesIO(b"missing"), media_id=f"{organisation.id}/{missing_id}", suffix="mp4"
        )
        storage.delete(missing_key)
        orphan_key = storage.save(
            BytesIO(b"orphan"), media_id=f"{organisation.id}/{orphan_id}", suffix="mp4"
        )

        present = VideoAsset(
            id=present_id, site_id=site.id, filename=f"{present_id}.mp4",
            storage_key=present_key, size_bytes=5, status="ready",
        )
        missing = VideoAsset(
            id=missing_id, site_id=site.id, filename=f"{missing_id}.mp4",
            storage_key=missing_key, size_bytes=7, status="ready",
        )
        deleted = VideoAsset(
            id=deleted_id, site_id=site.id, filename=f"{deleted_id}.mp4",
            storage_key=None, size_bytes=8, status="ready",
            deleted_at=datetime.now(timezone.utc),
        )
        incident = Incident(
            org_id=organisation.id, site_id=site.id,
            type="restricted_zone_intrusion", priority="medium",
            priority_reason="Integrity test.",
        )
        db.session.add_all([present, missing, deleted, incident])
        db.session.flush()
        job = ProcessingJob(
            video_asset_id=present.id, status="completed", progress_pct=100,
        )
        db.session.add(job)
        db.session.flush()
        db.session.add(Detection(
            processing_job_id=job.id, video_asset_id=present.id, label="person",
            bbox_json={"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
            frame_ts_s=1, created_at=datetime.now(timezone.utc),
        ))
        db.session.add_all([
            Evidence(
                incident_id=incident.id, video_asset_id=missing.id,
                clip_start_s=0, clip_end_s=1,
                storage_key=f"asset:{missing.id}#0.000-1.000",
            ),
            Evidence(
                incident_id=incident.id, video_asset_id=deleted.id,
                clip_start_s=0, clip_end_s=1,
                storage_key=f"asset:{deleted.id}#0.000-1.000",
            ),
        ])
        db.session.commit()

        report = build_integrity_report(db.session, storage)

        assert report["status"] == "issues_found"
        assert report["counts"]["incidents"] == 1
        assert report["counts"]["detections"] == 1
        assert report["counts"]["video_assets"] == 3
        assert report["counts"]["evidence"] == 2
        assert report["checks"]["missing_media_asset_ids"] == [str(missing_id)]
        assert len(report["checks"]["orphaned_evidence_ids"]) == 1
        assert report["checks"]["orphaned_detection_ids"] == []
        assert report["checks"]["unreferenced_media_asset_ids"] == [str(orphan_id)]
        assert set(storage.list_keys()) == {orphan_key, present_key}
        assert db.session.get(VideoAsset, missing_id) is not None
