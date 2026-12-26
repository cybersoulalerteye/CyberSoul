"""Evidence upload and site-authorized media acceptance coverage."""

from io import BytesIO
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Detection,
    EvidenceDeletionRequest,
    Incident,
    IncidentAction,
    Organisation,
    ProcessingJob,
    Site,
    User,
    UserSite,
    VideoAsset,
    VideoSource,
    WorkerTask,
)
from app.services.retention import RetentionService

MP4_HEADER = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"


@pytest.fixture
def evidence_app(tmp_path):
    app = create_app({
        "FLASK_ENV": "test",
        "TESTING": True,
        "SECRET_KEY": "test-only-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "MEDIA_ROOT": str(tmp_path),
        "MAX_UPLOAD_MB": 1,
    })
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def create_operator(app):
    with app.app_context():
        organisation = Organisation(name=f"Evidence test {uuid4()}")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Assigned site", timezone="UTC")
        other_site = Site(org_id=organisation.id, name="Other site", timezone="UTC")
        user = User(org_id=organisation.id, email=f"operator-{uuid4()}@example.test",
                    password_hash="test-hash", role="operator", is_active=True)
        db.session.add_all([site, other_site, user])
        db.session.flush()
        db.session.add(UserSite(user_id=user.id, site_id=site.id))
        db.session.commit()
        return str(user.id), organisation.id, site.id, other_site.id


def sign_in(client, user_id):
    with client.session_transaction() as session:
        session["user_id"] = user_id
        session.permanent = True


def test_upload_creates_queued_asset_and_job_atomically(evidence_app):
    user_id, _org_id, site_id, _other_site = create_operator(evidence_app)
    client = evidence_app.test_client()
    sign_in(client, user_id)

    response = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "file": (BytesIO(MP4_HEADER), "front-gate.mp4"),
    }, content_type="multipart/form-data")

    assert response.status_code == 202
    payload = response.get_json()
    assert payload["status"] == "queued"
    media_response = client.get(f"/api/evidence/{payload['id']}/media")
    assert media_response.status_code == 200
    assert media_response.data == MP4_HEADER
    assert media_response.headers["Cache-Control"] == "private, no-store, max-age=0"
    download_response = client.get(f"/api/evidence/{payload['id']}/media?download=true")
    assert download_response.status_code == 200
    assert "attachment" in download_response.headers["Content-Disposition"]
    with evidence_app.app_context():
        asset = db.session.get(VideoAsset, UUID(payload["id"]))
        job = db.session.get(ProcessingJob, UUID(payload["job_id"]))
        assert asset.status == "queued"
        assert asset.filename.endswith(".mp4")
        assert asset.original_name == "front-gate.mp4"
        assert asset.storage_key not in response.get_data(as_text=True)
        assert job.video_asset_id == asset.id
        assert job.status == "queued"
        audits = db.session.query(AuditLog).all()
        assert sum(
            item.details_json.get("legacy_action") == "evidence.uploaded"
            for item in audits
        ) == 1
        assert db.session.query(AuditLog).filter_by(action="footage_view").count() == 1
        assert db.session.query(AuditLog).filter_by(action="footage_export").count() == 1
        stored = evidence_app.extensions["evidence_storage"].open(asset.storage_key)
        with stored:
            assert stored.read() == MP4_HEADER


def test_upload_persists_capture_time_and_notes(evidence_app):
    user_id, _org_id, site_id, _other_site = create_operator(evidence_app)
    client = evidence_app.test_client()
    sign_in(client, user_id)
    captured_at = datetime.now(timezone.utc).isoformat()

    response = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "captured_at": captured_at,
        "notes": "Review entry at north gate.",
        "file": (BytesIO(MP4_HEADER), "review.mp4"),
    }, content_type="multipart/form-data")

    assert response.status_code == 202
    asset_id = response.get_json()["id"]
    metadata = client.get(f"/api/evidence/{asset_id}")
    assert metadata.status_code == 200
    assert metadata.get_json()["evidence"]["captured_at"] == captured_at
    assert metadata.get_json()["evidence"]["notes"] == "Review entry at north gate."


def test_source_list_is_limited_to_assigned_sites(evidence_app):
    user_id, _org_id, site_id, other_site_id = create_operator(evidence_app)
    with evidence_app.app_context():
        db.session.add_all([
            VideoSource(site_id=site_id, label="Allowed source", type="file", protocol="upload"),
            VideoSource(site_id=other_site_id, label="Hidden source", type="file", protocol="upload"),
        ])
        db.session.commit()
    client = evidence_app.test_client()
    sign_in(client, user_id)

    response = client.get("/api/sources")

    assert response.status_code == 200
    assert [item["label"] for item in response.get_json()["sources"]] == ["Allowed source"]
    forbidden = client.get(f"/api/sources?site_id={other_site_id}")
    assert forbidden.status_code == 403


def test_disguised_upload_is_rejected_without_database_rows(evidence_app):
    user_id, _org_id, site_id, _other_site = create_operator(evidence_app)
    client = evidence_app.test_client()
    sign_in(client, user_id)

    response = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "file": (BytesIO(b"not an mp4"), "renamed.mp4"),
    }, content_type="multipart/form-data")

    assert response.status_code == 415
    with evidence_app.app_context():
        assert db.session.query(VideoAsset).count() == 0
        assert db.session.query(ProcessingJob).count() == 0


def test_double_extension_upload_is_rejected(evidence_app):
    user_id, _org_id, site_id, _other_site = create_operator(evidence_app)
    client = evidence_app.test_client()
    sign_in(client, user_id)

    response = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "file": (BytesIO(MP4_HEADER), "camera.archive.mp4"),
    }, content_type="multipart/form-data")

    assert response.status_code == 415
    assert response.get_json()["error"]["code"] == "invalid_filename"
    with evidence_app.app_context():
        assert db.session.query(VideoAsset).count() == 0
        assert db.session.query(ProcessingJob).count() == 0


def test_per_file_upload_limit_is_enforced(evidence_app):
    user_id, _org_id, site_id, _other_site = create_operator(evidence_app)
    client = evidence_app.test_client()
    sign_in(client, user_id)
    over_limit = b"\x00" * (1024 * 1024 + 1)

    response = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "file": (BytesIO(over_limit), "large.mp4"),
    }, content_type="multipart/form-data")

    assert response.status_code == 413
    with evidence_app.app_context():
        assert db.session.query(VideoAsset).count() == 0
        assert db.session.query(ProcessingJob).count() == 0


def test_media_from_another_site_returns_forbidden(evidence_app):
    user_id, org_id, _site_id, other_site_id = create_operator(evidence_app)
    asset_id = uuid4()
    with evidence_app.app_context():
        db.session.add(VideoAsset(
            id=asset_id,
            site_id=other_site_id,
            filename=f"{asset_id}.mp4",
            storage_key=f"{org_id}/{asset_id}/original.mp4",
            original_name="other-site.mp4",
            size_bytes=len(MP4_HEADER),
            status="queued",
        ))
        db.session.commit()

    client = evidence_app.test_client()
    sign_in(client, user_id)
    response = client.get(f"/api/evidence/{asset_id}/media")

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "forbidden"


def test_site_scoped_incident_route_denies_unassigned_site(evidence_app):
    user_id, _org_id, _site_id, other_site_id = create_operator(evidence_app)
    client = evidence_app.test_client()
    sign_in(client, user_id)

    response = client.get(f"/api/auth/sites/{other_site_id}/incidents")

    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "forbidden"


def test_evidence_deletion_requires_a_different_admin_approver(evidence_app):
    user_id, _org_id, site_id, _other_site = create_operator(evidence_app)
    with evidence_app.app_context():
        organisation_id = db.session.query(Site).filter_by(id=site_id).one().org_id
        admin = User(
            org_id=organisation_id,
            email=f"admin-{uuid4()}@example.test",
            password_hash="test-hash",
            role="admin",
            is_active=True,
        )
        db.session.add(admin)
        db.session.commit()
        admin_id = str(admin.id)

    client = evidence_app.test_client()
    sign_in(client, user_id)
    upload = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "file": (BytesIO(MP4_HEADER), "review-before-delete.mp4"),
    }, content_type="multipart/form-data")
    asset_id = upload.get_json()["id"]
    request_response = client.delete(
        f"/api/evidence/{asset_id}", json={"reason": "Retention request from the site."},
    )
    assert request_response.status_code == 202
    deletion_id = request_response.get_json()["deletion_request"]["id"]

    sign_in(client, admin_id)
    approval = client.post(
        f"/api/evidence/deletion-requests/{deletion_id}/approve",
        json={"approval_reason": "Reviewed and approved."},
    )
    assert approval.status_code == 200
    assert approval.get_json()["deletion_request"]["status"] == "completed"
    assert "permanently removed" in approval.get_json()["irreversible_note"]
    assert client.get(f"/api/evidence/{asset_id}/media").status_code == 404

    with evidence_app.app_context():
        asset = db.session.get(VideoAsset, UUID(asset_id))
        assert asset.deleted_at is not None
        assert asset.storage_key is None
        assert db.session.query(AuditLog).filter_by(action="delete_request").count() == 3

    second_upload = client.post("/api/evidence", data={
        "site_id": str(site_id),
        "file": (BytesIO(MP4_HEADER), "self-review.mp4"),
    }, content_type="multipart/form-data")
    second_asset_id = second_upload.get_json()["id"]
    own_request = client.delete(
        f"/api/evidence/{second_asset_id}", json={"reason": "Admin requested deletion."},
    ).get_json()["deletion_request"]
    self_approval = client.post(
        f"/api/evidence/deletion-requests/{own_request['id']}/approve",
        json={"approval_reason": "Cannot approve my own request."},
    )
    assert self_approval.status_code == 409
    assert self_approval.get_json()["error"]["code"] == "separation_of_duties_required"


def test_retention_worker_purges_detections_and_reports_media_candidates(evidence_app):
    _user_id, org_id, site_id, _other_site = create_operator(evidence_app)
    asset_id = uuid4()
    with evidence_app.app_context():
        storage = evidence_app.extensions["evidence_storage"]
        key = storage.save(
            BytesIO(MP4_HEADER),
            media_id=f"{org_id}/{asset_id}",
            suffix="mp4",
        )
        asset = VideoAsset(
            id=asset_id,
            site_id=site_id,
            filename=f"{asset_id}.mp4",
            storage_key=key,
            original_name="expired.mp4",
            size_bytes=len(MP4_HEADER),
            status="ready",
            created_at=datetime.now(timezone.utc) - timedelta(days=31),
        )
        db.session.add(asset)
        db.session.flush()
        job = ProcessingJob(video_asset_id=asset_id, status="completed", progress_pct=100)
        db.session.add(job)
        db.session.flush()
        detection_id = uuid4()
        detection = Detection(
            id=detection_id,
            processing_job_id=job.id, video_asset_id=asset_id, label="person",
            confidence=None, bbox_json={"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4},
            frame_ts_s=1, created_at=datetime.now(timezone.utc) - timedelta(days=31),
        )
        incident = Incident(
            org_id=org_id, site_id=site_id, type="restricted_zone_intrusion",
            priority="medium", priority_reason="Operator review required.",
        )
        db.session.add_all([detection, incident])
        db.session.flush()
        action = IncidentAction(
            incident_id=incident.id, action_type="created", to_value="new",
        )
        audit = AuditLog(
            org_id=org_id,
            action="status_change",
            object_type="incident",
            object_id=str(incident.id),
        )
        db.session.add_all([action, audit])
        db.session.commit()

        task = RetentionService(db.session).purge_expired(retention_days=30)

        assert task.status == "completed"
        assert task.details_json["media_eligible_for_review"] == 1
        assert task.details_json["media_blocked"] == 0
        assert task.details_json["detections_purged"] == 1
        assert task.task_type == "retention_purge"
        assert task.details_json["retention_policy"] == {
            "version": "readme-08-v1",
            "retention_days": 30,
            "detection_retention_days": 30,
            "purgeable_datasets": ["raw_detections", "evidence_media"],
            "indefinite_datasets": ["incidents", "incident_actions", "audit_logs"],
        }
        assert db.session.get(VideoAsset, asset_id).storage_key == key
        with storage.open(key) as stored:
            assert stored.read() == MP4_HEADER
        assert db.session.get(Detection, detection_id) is None
        assert db.session.get(Incident, incident.id) is not None
        assert db.session.get(IncidentAction, action.id) is not None
        assert db.session.get(AuditLog, audit.id) is not None
        assert db.session.query(WorkerTask).filter_by(task_type="retention_purge").count() == 1
        assert db.session.query(AuditLog).filter_by(action="retention_change").count() == 0


def test_retention_report_marks_unresolved_deletion_requests_blocked(evidence_app):
    user_id, org_id, site_id, _other_site = create_operator(evidence_app)
    asset_id = uuid4()
    with evidence_app.app_context():
        storage = evidence_app.extensions["evidence_storage"]
        key = storage.save(
            BytesIO(MP4_HEADER),
            media_id=f"{org_id}/{asset_id}",
            suffix="mp4",
        )
        asset = VideoAsset(
            id=asset_id,
            site_id=site_id,
            filename=f"{asset_id}.mp4",
            storage_key=key,
            original_name="pending-delete.mp4",
            size_bytes=len(MP4_HEADER),
            status="ready",
            created_at=datetime.now(timezone.utc) - timedelta(days=31),
        )
        db.session.add(asset)
        db.session.flush()
        db.session.add(EvidenceDeletionRequest(
            video_asset_id=asset_id,
            requested_by_user_id=UUID(user_id),
            reason="Awaiting review.",
            status="pending",
        ))
        db.session.commit()

        task = RetentionService(db.session).purge_expired(retention_days=30)

        assert task.details_json["media_eligible_for_review"] == 0
        assert task.details_json["media_blocked"] == 1
        assert db.session.get(VideoAsset, asset_id).storage_key == key
        with storage.open(key) as stored:
            assert stored.read() == MP4_HEADER
