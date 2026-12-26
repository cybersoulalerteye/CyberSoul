"""Cross-organisation denial coverage for tenant-owned API reads."""

from io import BytesIO
from uuid import uuid4

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Incident,
    Organisation,
    Site,
    User,
    UserSite,
    VideoAsset,
)
from app.storage.local import LocalEvidenceStorage


@pytest.fixture
def tenant_records(tmp_path):
    app = create_app({
        "FLASK_ENV": "test",
        "TESTING": True,
        "SECRET_KEY": "test-only-secret",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "MEDIA_ROOT": str(tmp_path / "media"),
    })
    with app.app_context():
        db.create_all()
        first_org = Organisation(name=f"First tenant {uuid4()}")
        second_org = Organisation(name=f"Second tenant {uuid4()}")
        db.session.add_all([first_org, second_org])
        db.session.flush()

        first_site = Site(org_id=first_org.id, name="First site", timezone="UTC")
        second_site = Site(org_id=second_org.id, name="Second site", timezone="UTC")
        first_user = User(
            org_id=first_org.id,
            email=f"first-{uuid4()}@example.test",
            password_hash="test-hash",
            role="operator",
        )
        second_user = User(
            org_id=second_org.id,
            email=f"second-{uuid4()}@example.test",
            password_hash="test-hash",
            role="operator",
        )
        db.session.add_all([first_site, second_site, first_user, second_user])
        db.session.flush()
        db.session.add_all([
            UserSite(user_id=first_user.id, site_id=first_site.id),
            UserSite(user_id=second_user.id, site_id=second_site.id),
        ])

        incident = Incident(
            org_id=second_org.id,
            site_id=second_site.id,
            type="restricted_zone_intrusion",
            priority="high",
            priority_reason="Tenant isolation test.",
        )
        mismatched_incident = Incident(
            org_id=second_org.id,
            site_id=first_site.id,
            type="restricted_zone_intrusion",
            priority="high",
            priority_reason="Inconsistent ownership test.",
        )
        db.session.add_all([incident, mismatched_incident])
        db.session.flush()

        asset_id = uuid4()
        storage = LocalEvidenceStorage(app.config["MEDIA_ROOT"])
        storage_key = storage.save(
            BytesIO(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"),
            media_id=f"{second_org.id}/{asset_id}",
            suffix="mp4",
        )
        asset = VideoAsset(
            id=asset_id,
            site_id=second_site.id,
            filename=f"{asset_id}.mp4",
            storage_key=storage_key,
            size_bytes=24,
            status="ready",
        )
        db.session.add(asset)
        db.session.add(AuditLog(
            org_id=second_org.id,
            user_id=second_user.id,
            action="view",
            object_type="incident",
            object_id=incident.short_code,
        ))
        db.session.add(AuditLog(
            org_id=first_org.id,
            user_id=second_user.id,
            action="view",
            object_type="incident",
            object_id=mismatched_incident.short_code,
        ))
        db.session.commit()

        records = {
            "app": app,
            "user_id": str(first_user.id),
            "incident_code": incident.short_code,
            "mismatched_incident_code": mismatched_incident.short_code,
            "asset_id": asset.id,
        }
        yield records
        db.session.remove()
        db.drop_all()


def test_tenant_cannot_read_other_organisation_incident_media_or_audit(
    tenant_records,
):
    app = tenant_records["app"]
    client = app.test_client()
    with client.session_transaction() as session:
        session["user_id"] = tenant_records["user_id"]

    incident_response = client.get(
        f"/api/incidents/{tenant_records['incident_code']}"
    )
    metadata_response = client.get(
        f"/api/evidence/{tenant_records['asset_id']}"
    )
    media_response = client.get(
        f"/api/evidence/{tenant_records['asset_id']}/media"
    )
    audit_response = client.get("/api/audit")
    incident_list_response = client.get("/api/incidents")
    mismatched_incident_response = client.get(
        f"/api/incidents/{tenant_records['mismatched_incident_code']}"
    )

    assert incident_response.status_code == 404
    assert metadata_response.status_code == 404
    assert media_response.status_code == 404
    assert audit_response.status_code == 200
    assert audit_response.get_json()["entries"] == []
    assert incident_list_response.status_code == 200
    assert tenant_records["mismatched_incident_code"] not in {
        row["short_code"]
        for row in incident_list_response.get_json()["incidents"]
    }
    assert mismatched_incident_response.status_code == 404
