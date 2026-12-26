"""Incident lifecycle acceptance coverage."""

from uuid import UUID, uuid4
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app.errors import ApiError
from app.extensions import db
from app.models import (
    AuditLog,
    Detection,
    Evidence,
    Incident,
    IncidentAction,
    Organisation,
    ProcessingJob,
    Rule,
    RuleVersion,
    Site,
    User,
    VideoAsset,
)
from app.pagination import encode_cursor
from app.rules.priority import evaluate_detections
from app.schemas.incidents import CreateIncidentRequest, NoteRequest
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
                      label="person", confidence=0.94,
                      bbox_json={"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
                      frame_ts_s=3.0, tracker_id="person-7"),
            Detection(processing_job_id=job.id, video_asset_id=asset.id,
                      label="person", confidence=0.76,
                      bbox_json={"x": 0.2, "y": 0.1, "w": 0.2, "h": 0.2},
                      frame_ts_s=8.0, tracker_id="person-7"),
        ]
        rule = Rule(org_id=organisation.id, site_id=site.id, name="Restricted zone rule",
                    event_type="restricted_zone_intrusion",
                    zone_json={"polygon": [
                        {"x": 0, "y": 0}, {"x": 1, "y": 0},
                        {"x": 1, "y": 1}, {"x": 0, "y": 1},
                    ]},
                    priority="high", enabled=True)
        db.session.add_all([*detections, rule])
        db.session.flush()
        db.session.add(RuleVersion(
            rule_id=rule.id,
            version=rule.version,
            snapshot_json={"id": str(rule.id), "version": rule.version},
        ))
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
            "incident_type": "restricted_zone_intrusion",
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
        assert isinstance(first.id, UUID)
        assert first.id == second.id
        assert first.short_code == second.short_code
        assert service.serialize(first)["id"] == first.short_code
        job = db.session.get(ProcessingJob, first.processing_job_id)
        assert job is not None
        assert first.model_id == job.model_id
        assert service.serialize(first)["model_id"] == job.model_id
        assert db.session.query(Incident).count() == 1


def test_incident_cannot_be_resolved_before_human_review(app, incident_records):
    with app.app_context():
        actor = incident_records["actor"]
        site = incident_records["site"]
        service = IncidentService(db.session)
        incident, created = service.create(
            actor,
            {site.id},
            site_id=site.id,
            source_id=None,
            video_asset_id=None,
            detection_ids=[item.id for item in incident_records["detections"]],
            clip_start_s=None,
            clip_end_s=None,
            incident_type="restricted_zone_intrusion",
            ip="127.0.0.1",
        )
        assert created
        assert incident.review_label is None
        incident.status = "investigating"
        db.session.commit()

        with pytest.raises(ApiError) as error:
            service.change_status(actor, incident, "resolved", "127.0.0.1")

        assert error.value.code == "resolution_requires_label"


def test_incident_cursor_uses_created_at_and_id_for_ties(app, incident_records):
    with app.app_context():
        site = incident_records["site"]
        created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        incidents = [
            Incident(
                org_id=incident_records["actor"].org_id,
                site_id=site.id,
                type="restricted_zone_intrusion",
                priority="medium",
                priority_reason="Review required.",
                created_at=created_at,
                updated_at=created_at,
            )
            for _ in range(3)
        ]
        db.session.add_all(incidents)
        db.session.commit()

        service = IncidentService(db.session)
        first_batch = service.list_incidents({site.id}, limit=3)
        first_page = first_batch[:2]
        cursor = encode_cursor(first_page[-1].created_at, first_page[-1].id)
        second_batch = service.list_incidents(
            {site.id}, limit=3, cursor=cursor
        )

        assert len(first_batch) == 3
        assert [item.id for item in first_page + second_batch] == [
            item.id for item in sorted(incidents, key=lambda row: row.id, reverse=True)
        ]
        with pytest.raises(ApiError, match="cursor is invalid"):
            service.list_incidents({site.id}, limit=3, cursor="invalid")


def test_incident_route_exposes_cursor_pages_and_search_filter(
    app, incident_records,
):
    with app.app_context():
        actor = incident_records["actor"]
        actor.role = "admin"
        site = incident_records["site"]
        created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        db.session.add_all([
            Incident(
                org_id=actor.org_id,
                site_id=site.id,
                type="restricted_zone_intrusion",
                priority="medium",
                priority_reason="Review required.",
                created_at=created_at,
                updated_at=created_at,
            )
            for _ in range(3)
        ])
        db.session.commit()
        user_id = str(actor.id)

    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = user_id

    first_response = client.get("/api/incidents?limit=2&q=restricted")
    assert first_response.status_code == 200
    first_page = first_response.get_json()
    assert len(first_page["incidents"]) == 2
    assert first_page["page_size"] == 2
    assert first_page["next_cursor"]

    second_response = client.get(
        f"/api/incidents?limit=2&q=restricted&cursor={first_page['next_cursor']}"
    )
    assert second_response.status_code == 200
    second_page = second_response.get_json()
    assert len(second_page["incidents"]) == 1
    assert second_page["next_cursor"] is None


def test_site_incident_route_uses_same_cursor_contract(app, incident_records):
    with app.app_context():
        actor = incident_records["actor"]
        actor.role = "admin"
        site = incident_records["site"]
        incidents = [
            Incident(
                org_id=actor.org_id,
                site_id=site.id,
                type="restricted_zone_intrusion",
                priority="medium",
                priority_reason="Review required.",
            )
            for _ in range(2)
        ]
        db.session.add_all(incidents)
        db.session.commit()
        user_id = str(actor.id)

    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = user_id

    response = client.get(f"/api/auth/sites/{site.id}/incidents?limit=1")

    assert response.status_code == 200
    payload = response.get_json()
    assert len(payload["incidents"]) == 1
    assert payload["page_size"] == 1
    assert payload["next_cursor"]


def test_single_detection_creates_positive_clip_and_structured_action(app, incident_records):
    with app.app_context():
        service = IncidentService(db.session)
        incident, created = service.create(
            incident_records["actor"],
            {incident_records["site"].id},
            site_id=incident_records["site"].id,
            source_id=None,
            video_asset_id=None,
            detection_ids=[incident_records["detections"][0].id],
            clip_start_s=None,
            clip_end_s=None,
            incident_type="restricted_zone_intrusion",
            ip="127.0.0.1",
        )

        assert created
        evidence = db.session.query(Evidence).one()
        assert evidence.clip_end_s > evidence.clip_start_s
        action = db.session.query(IncidentAction).one()
        assert action.id > 0
        assert action.action_type == "created"
        assert action.from_value is None
        assert action.to_value == "new"
        assert "storage_key" not in action.payload_json
        assert "asset:" not in repr(action.payload_json)
        assert incident.id == action.incident_id
        assert incident.rule_id is not None
        assert incident.rule_version == 1
        assert incident.priority_factors_json == ["restricted zone"]


def test_incident_view_export_and_label_are_recorded_in_both_histories(
    app, incident_records
):
    with app.app_context():
        actor = incident_records["actor"]
        site_id = incident_records["site"].id
        service = IncidentService(db.session)
        incident = Incident(
            org_id=actor.org_id,
            site_id=site_id,
            type="restricted_zone_intrusion",
            priority="high",
            priority_reason="Operator review required.",
        )
        db.session.add(incident)
        db.session.commit()

        service.label(actor, incident, "genuine", None, {site_id}, "127.0.0.1")
        service.record_view(actor, incident, "127.0.0.1")
        service.record_export(
            actor, [incident], object_type="incident",
            object_id=incident.short_code, ip="127.0.0.1", count=1,
        )

        actions = {
            action.action_type: action
            for action in db.session.query(IncidentAction).all()
        }
        assert actions["labeled"].from_value is None
        assert actions["labeled"].to_value == "genuine"
        assert actions["viewed"].to_value == "viewed"
        assert actions["exported"].to_value == "exported"
        assert db.session.query(IncidentAction).count() == 3
        audit_actions = {
            row.action for row in db.session.query(AuditLog).all()
        }
        assert {"view", "export"}.issubset(audit_actions)
        assert any(
            row.details_json.get("legacy_action") == "incident.labeled"
            for row in db.session.query(AuditLog).all()
        )


def test_status_change_records_from_and_to_values(app, incident_records):
    with app.app_context():
        actor = incident_records["actor"]
        incident = Incident(
            org_id=actor.org_id,
            site_id=incident_records["site"].id,
            type="restricted_zone_intrusion",
            priority="high",
            priority_reason="Operator review required.",
            status="assigned",
            owner_user_id=actor.id,
        )
        db.session.add(incident)
        db.session.commit()

        updated = IncidentService(db.session).change_status(
            actor, incident, "acknowledged", "127.0.0.1"
        )

        action = db.session.query(IncidentAction).one()
        assert updated.status == "acknowledged"
        assert action.action_type == "acknowledged"
        assert action.from_value == "assigned"
        assert action.to_value == "acknowledged"


def test_incident_actions_cannot_be_updated_or_deleted_through_orm(
    app, incident_records
):
    with app.app_context():
        actor = incident_records["actor"]
        incident = Incident(
            org_id=actor.org_id,
            site_id=incident_records["site"].id,
            type="restricted_zone_intrusion",
            priority="high",
            priority_reason="Operator review required.",
        )
        db.session.add(incident)
        db.session.flush()
        action = IncidentAction(
            incident_id=incident.id, user_id=actor.id,
            action_type="created", to_value="new", payload_json={},
        )
        db.session.add(action)
        db.session.commit()

        action.to_value = "tampered"
        with pytest.raises(RuntimeError, match="append-only"):
            db.session.commit()
        db.session.rollback()

        action = db.session.get(IncidentAction, action.id)
        assert action is not None
        db.session.delete(action)
        with pytest.raises(RuntimeError, match="append-only"):
            db.session.commit()
        db.session.rollback()
        assert db.session.get(IncidentAction, action.id) is not None


def test_evidence_clip_cannot_exceed_asset_duration(app, incident_records):
    with app.app_context():
        asset = incident_records["asset"]
        asset.duration_s = 4
        db.session.commit()

        with pytest.raises(ApiError, match="exceeds the recorded asset duration"):
            IncidentService(db.session).create(
                incident_records["actor"],
                {incident_records["site"].id},
                site_id=incident_records["site"].id,
                source_id=None,
                video_asset_id=asset.id,
                detection_ids=None,
                clip_start_s=3,
                clip_end_s=5,
                incident_type="restricted_zone_intrusion",
                ip="127.0.0.1",
            )


def test_manual_evidence_requires_a_positive_clip_range():
    with pytest.raises(ValueError, match="after clip_start_s"):
        CreateIncidentRequest.model_validate({
            "site_id": str(uuid4()),
            "video_asset_id": str(uuid4()),
            "clip_start_s": 2.0,
            "clip_end_s": 2.0,
            "type": "restricted_zone_intrusion",
        })


def test_note_rejects_html_markup_and_keeps_plain_text():
    with pytest.raises(ValueError, match="HTML markup"):
        NoteRequest.model_validate({"text": "<script>alert(1)</script>"})

    request = NoteRequest.model_validate({"text": "No HTML; only plain text."})
    assert request.text == "No HTML; only plain text."


def test_normalized_bbox_detections_associate_into_one_candidate():
    rule = Rule(
        name="Restricted zone rule",
        event_type="restricted_zone_intrusion",
        zone_json={"polygon": [
            {"x": 0, "y": 0}, {"x": 1, "y": 0},
            {"x": 1, "y": 1}, {"x": 0, "y": 1},
        ]},
        persistence_s=1,
        cooldown_s=0,
        priority="medium",
        enabled=True,
    )
    detections = [
        {"id": str(uuid4()), "label": "person", "frame_ts_s": 0,
         "bbox_json": {"x": 0.2, "y": 0.2, "w": 0.2, "h": 0.2}},
        {"id": str(uuid4()), "label": "person", "frame_ts_s": 2,
         "bbox_json": {"x": 0.21, "y": 0.2, "w": 0.2, "h": 0.2}},
    ]

    candidates = evaluate_detections(rule, detections)

    assert len(candidates) == 1
    assert candidates[0].detection_ids == [item["id"] for item in detections]


def test_detection_label_has_database_check(app, incident_records):
    with app.app_context():
        asset = incident_records["asset"]
        job = db.session.query(ProcessingJob).filter_by(video_asset_id=asset.id).one()
        db.session.add(Detection(
            processing_job_id=job.id, video_asset_id=asset.id,
            label="unknown", confidence=0.5,
            bbox_json={"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2},
            frame_ts_s=0,
        ))

        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_invalid_transition_returns_allowed_states(app, incident_records):
    with app.app_context():
        incident = Incident(
            org_id=incident_records["actor"].org_id,
            site_id=incident_records["site"].id,
            type="restricted_zone_intrusion",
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
