"""Audit taxonomy, scoping, and sensitive-detail protection."""

from uuid import uuid4

import pytest

from app.extensions import db
from app.models import AuditLog, Organisation, Site, User
from app.repositories.auth import (
    AUDIT_ACTIONS,
    AUDIT_OBJECT_TYPES,
    SYSTEM_AUDIT_ORG_ID,
    SYSTEM_AUDIT_ORG_NAME,
    AuditRepository,
)
from app.services.reports import ReportService


@pytest.fixture
def audit_records(app):
    with app.app_context():
        db.create_all()
        system_org = Organisation(
            id=SYSTEM_AUDIT_ORG_ID,
            name=SYSTEM_AUDIT_ORG_NAME,
        )
        organisation = Organisation(name=f"Audit test {uuid4()}")
        db.session.add_all([system_org, organisation])
        db.session.flush()
        site = Site(org_id=organisation.id, name="Audit site", timezone="UTC")
        user = User(
            org_id=organisation.id,
            email=f"admin-{uuid4()}@example.test",
            password_hash="test-hash",
            role="admin",
            is_active=True,
        )
        db.session.add_all([site, user])
        db.session.commit()
        yield {"actor": user, "organisation": organisation, "site": site}
        db.session.remove()
        db.drop_all()


def test_repository_enforces_taxonomy_and_sanitized_details(audit_records):
    actor = audit_records["actor"]
    repository = AuditRepository(db.session)

    repository.record(
        action="evidence.uploaded",
        object_type="video_asset",
        object_id=str(uuid4()),
        user_id=actor.id,
        org_id=actor.org_id,
        ip="127.0.0.1",
        details={"status": "queued"},
    )
    repository.record(
        action="login_failed",
        object_type="auth",
        object_id="unknown",
        user_id=None,
        org_id=None,
        ip="127.0.0.1",
        details={"failure_code": "rate_limited"},
    )
    db.session.commit()

    rows = db.session.query(AuditLog).order_by(AuditLog.id).all()
    assert rows[0].action == "status_change"
    assert rows[0].object_type == "evidence"
    assert rows[0].details_json["legacy_action"] == "evidence.uploaded"
    assert rows[0].details_json["legacy_object_type"] == "video_asset"
    assert rows[1].org_id == SYSTEM_AUDIT_ORG_ID
    assert rows[1].action == "login_failed"
    assert isinstance(rows[0].id, int)
    assert {row.action for row in rows}.issubset(AUDIT_ACTIONS)
    assert {row.object_type for row in rows}.issubset(AUDIT_OBJECT_TYPES)

    with pytest.raises(ValueError, match="Unsupported audit action"):
        repository.record(
            action="unexpected_event",
            object_type="auth",
            object_id="unknown",
            user_id=actor.id,
            org_id=actor.org_id,
            ip=None,
        )
    with pytest.raises(ValueError, match="Unsupported audit object type"):
        repository.record(
            action="view",
            object_type="unexpected_object",
            object_id="anything",
            user_id=actor.id,
            org_id=actor.org_id,
            ip=None,
        )
    with pytest.raises(ValueError, match="prohibited field"):
        repository.record(
            action="view",
            object_type="incident",
            object_id="A7F2",
            user_id=actor.id,
            org_id=actor.org_id,
            ip=None,
            details={"storage_key": "private/path"},
        )
    with pytest.raises(ValueError, match="sensitive data"):
        repository.record(
            action="view",
            object_type="incident",
            object_id="A7F2",
            user_id=actor.id,
            org_id=actor.org_id,
            ip=None,
            details={"comment": "Contact operator@example.test"},
        )


def test_audit_history_can_be_filtered_by_object_and_exports_are_audited(
    audit_records,
):
    actor = audit_records["actor"]
    audit = AuditRepository(db.session)
    audit.record(
        action="incident.created",
        object_type="incident",
        object_id="A7F2",
        user_id=actor.id,
        org_id=actor.org_id,
        ip=None,
        details={"status": "new"},
    )
    db.session.commit()

    service = ReportService(db.session)
    rows = service.audit_rows(
        actor,
        {audit_records["site"].id},
        object_type="incident",
        object_id="A7F2",
    )
    assert len(rows) == 1
    assert rows[0].action == "status_change"

    service.record_export(
        actor,
        None,
        object_type="audit_export",
        object_id="filtered",
        count=1,
    )
    export = db.session.query(AuditLog).filter_by(
        action="export", object_id="filtered"
    ).one()
    assert export.object_type == "org"
    assert export.details_json["legacy_object_type"] == "audit_export"
