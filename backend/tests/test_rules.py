"""Rule validation, version history, and priority factor coverage."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.extensions import db
from app.models import AuditLog, Organisation, Rule, RuleVersion, Site, User
from app.rules.priority import PriorityRuleEngine
from app.schemas.rules import RuleCreate, TimeWindow, Zone
from app.services.rules import RuleService

POLYGON = {
    "polygon": [
        {"x": 0, "y": 0},
        {"x": 1, "y": 0},
        {"x": 1, "y": 1},
        {"x": 0, "y": 1},
    ]
}


@pytest.fixture
def rule_records(app):
    with app.app_context():
        db.create_all()
        organisation = Organisation(name=f"Rule test {uuid4()}")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Rule site", timezone="UTC")
        admin = User(
            org_id=organisation.id,
            email=f"admin-{uuid4()}@example.test",
            password_hash="test-hash",
            role="admin",
            is_active=True,
        )
        db.session.add_all([site, admin])
        db.session.commit()
        yield {"organisation": organisation, "site": site, "actor": admin}
        db.session.remove()
        db.drop_all()


def _rule_data(site_id, **overrides):
    data = {
        "site_id": site_id,
        "name": "Night perimeter",
        "event_type": "restricted_zone_intrusion",
        "zone": POLYGON,
        "persistence_s": 10,
        "cooldown_s": 60,
        "time_window": {
            "days": [1, 2, 3, 4, 5],
            "from": "22:00",
            "to": "06:00",
        },
        "priority": "medium",
        "enabled": True,
    }
    data.update(overrides)
    return data


def test_zone_and_time_window_validation_reject_invalid_values():
    with pytest.raises(ValidationError):
        Zone.model_validate({
            "polygon": [
                {"x": 0, "y": 0},
                {"x": 1, "y": 1},
                {"x": 0, "y": 1},
                {"x": 1, "y": 0},
            ]
        })

    with pytest.raises(ValidationError):
        TimeWindow.model_validate({"days": [1, 7], "from": "22:00", "to": "06:00"})
    with pytest.raises(ValidationError):
        TimeWindow.model_validate({"days": [1], "from": "24:00", "to": "06:00"})
    with pytest.raises(ValidationError):
        RuleCreate.model_validate(_rule_data(None, persistence_s=3601))
    with pytest.raises(ValidationError):
        RuleCreate.model_validate(_rule_data(None, cooldown_s=86401))
    with pytest.raises(ValidationError):
        RuleCreate.model_validate(_rule_data(None, persistence_s=1.5))


def test_legacy_time_window_keys_remain_accepted_and_emit_canonical_shape():
    window = TimeWindow.model_validate({"days": [1], "start": "22:00", "end": "06:00"})

    assert window.model_dump(by_alias=True) == {
        "days": [1],
        "from": "22:00",
        "to": "06:00",
    }


def test_rule_create_and_material_updates_record_immutable_versions(rule_records):
    actor = rule_records["actor"]
    site_id = rule_records["site"].id
    service = RuleService(db.session)

    rule, overlap = service.create(
        actor, {site_id}, _rule_data(site_id), "127.0.0.1"
    )
    assert not overlap
    assert rule.org_id == actor.org_id
    assert rule.version == 1

    service.update(actor, rule, {"priority": "high"}, "127.0.0.1")
    assert rule.version == 2
    assert db.session.query(RuleVersion).filter_by(rule_id=rule.id).count() == 2
    versions = {
        item.version: item.snapshot_json
        for item in db.session.query(RuleVersion).filter_by(rule_id=rule.id).all()
    }
    assert versions[1]["priority"] == "medium"
    assert versions[2]["priority"] == "high"
    assert versions[2]["time_window_json"] == {
        "days": [1, 2, 3, 4, 5],
        "from": "22:00",
        "to": "06:00",
    }

    audit_count = db.session.query(AuditLog).count()
    service.update(actor, rule, {"priority": "high"}, "127.0.0.1")
    assert rule.version == 2
    assert db.session.query(RuleVersion).filter_by(rule_id=rule.id).count() == 2
    assert db.session.query(AuditLog).count() == audit_count


def test_disabled_rules_are_not_selected(rule_records):
    actor = rule_records["actor"]
    site_id = rule_records["site"].id
    rule, _ = RuleService(db.session).create(
        actor, {site_id}, _rule_data(site_id, enabled=False), "127.0.0.1"
    )

    selected = PriorityRuleEngine(db.session).select_rule(
        site_id, rule.event_type, actor.org_id
    )

    assert selected is None


def test_overnight_window_uses_selected_start_day_and_stores_factors(rule_records):
    rule = Rule(
        org_id=rule_records["organisation"].id,
        name="Monday overnight",
        event_type="restricted_zone_intrusion",
        zone_json=POLYGON,
        persistence_s=0,
        cooldown_s=0,
        time_window_json={"days": [1], "from": "22:00", "to": "06:00"},
        priority="low",
        enabled=True,
    )
    active = PriorityRuleEngine.explain(
        rule,
        at=datetime(2026, 12, 8, 2, tzinfo=timezone.utc),
        timezone_name="UTC",
    )
    inactive = PriorityRuleEngine.explain(
        rule,
        at=datetime(2026, 12, 8, 7, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert active["priority"] == "high"
    assert any("after-hours" in factor for factor in active["factors"])
    assert inactive["priority"] == "medium"
    assert inactive["factors"] == ["restricted zone"]
