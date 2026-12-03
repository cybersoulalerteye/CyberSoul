"""Evidence upload and site-authorized media acceptance coverage."""

from io import BytesIO
from uuid import uuid4

import pytest

from app import create_app
from app.extensions import db
from app.models import AuditLog, Organisation, ProcessingJob, Site, User, UserSite, VideoAsset

MP4_HEADER = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"


@pytest.fixture
def evidence_app(tmp_path):
    app = create_app({
        "FLASK_ENV": "testing",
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
        assert db.session.query(AuditLog).filter_by(action="evidence.uploaded").count() == 1
        assert db.session.query(AuditLog).filter_by(action="footage_view").count() == 1
        assert db.session.query(AuditLog).filter_by(action="footage_export").count() == 1
        stored = evidence_app.extensions["evidence_storage"].open(asset.storage_key)
        with stored:
            assert stored.read() == MP4_HEADER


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
