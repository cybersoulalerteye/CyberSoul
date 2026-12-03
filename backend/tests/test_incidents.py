"""Incident lifecycle acceptance coverage."""

from uuid import uuid4

import pytest

from app.errors import ApiError
from app.extensions import db
from app.models import (
    Detection,
    Incident,
    Organisation,
    ProcessingJob,
    Rule,
    Site,
    User,
    VideoAsset,
)
from app.services.incidents import IncidentService


@pytest.fixture
def incident_records(app):
    with app.app_context():
        db.create_all()
        organisation = Organisation(name="Incident test organisation")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Site A", timezone="UTC")
        user = User(org_id=organisation.id, email=f"operator-{uuid4()}@example.test",
                    password_hash="test-hash", role="operator", is_active=True)
        db.session.add_all([site, user])
        db.session.flush()
        asset = VideoAsset(site_id=site.id, filename=f"{uuid4().hex}.mp4",
                           size_bytes=100, status="ready")
        db.session.add(asset)
        db.session.flush()
        job = ProcessingJob(video_asset_id=asset.id, status="completed", progress_pct=100)
        db.session.add(job)
        db.session.flush()
        detections = [
            Detection(processing_job_id=job.id, video_asset_id=asset.id,
                      label="person", confidence=0.94, bbox_json={"x": 1},
                      frame_ts_s=3.0, tracker_id="person-7"),
            Detection(processing_job_id=job.id, video_asset_id=asset.id,
                      label="person", confidence=0.76, bbox_json={"x": 2},
                      frame_ts_s=8.0, tracker_id="person-7"),
        ]
        rule = Rule(site_id=site.id, name="Restricted zone rule", event_type="intrusion",
                    priority="high", enabled=True)
        db.session.add_all([*detections, rule])
        db.session.commit()
        yield {"actor": user, "site": site, "asset": asset, "detections": detections}
        db.session.remove()
        db.drop_all()


def test_detection_group_submissions_create_one_incident(app, incident_records):
    with app.app_context():
        service = IncidentService(db.session)
        args = {
            "site_id": incident_records["site"].id,
            "source_id": None,
            "video_asset_id": None,
            "detection_ids": [item.id for item in incident_records["detections"]],
            "clip_start_s": None,
            "clip_end_s": None,
            "incident_type": "intrusion",
            "ip": "127.0.0.1",
        }
        first, created_first = service.create(
            incident_records["actor"], {incident_records["site"].id}, **args
        )
        second, created_second = service.create(
            incident_records["actor"], {incident_records["site"].id}, **args
        )

        assert created_first is True
        assert created_second is False
        assert first.id == second.id
        assert db.session.query(Incident).count() == 1


def test_invalid_transition_returns_allowed_states(app, incident_records):
    with app.app_context():
        incident = Incident(
            site_id=incident_records["site"].id,
            type="intrusion",
            priority="high",
            priority_reason="Matched rule: Restricted zone rule",
            status="new",
        )
        db.session.add(incident)
        db.session.commit()

        with pytest.raises(ApiError) as caught:
            IncidentService(db.session).change_status(
                incident_records["actor"], incident, "closed", "127.0.0.1"
            )

        assert caught.value.status_code == 409
        assert caught.value.details["allowed"] == ["assigned"]
