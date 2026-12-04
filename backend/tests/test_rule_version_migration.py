"""SQLite migration coverage for rule snapshots and incident references."""

from datetime import datetime, timezone
from uuid import uuid4

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Incident, Organisation, Site, User
from app.repositories.auth import SYSTEM_AUDIT_ORG_ID


def test_rule_version_migration_backfills_and_round_trips(app):
    with app.app_context():
        config = Config("alembic.ini")
        command.upgrade(config, "0012_evidence_action_history")

        organisation = Organisation(name="Migration fixture")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Migration site", timezone="UTC")
        user = User(
            org_id=organisation.id,
            email=f"{uuid4()}@example.test",
            password_hash="test-hash",
            role="admin",
        )
        db.session.add_all([site, user])
        db.session.flush()

        rule_id, incident_id = uuid4(), uuid4()
        legacy_login_id, legacy_admin_id = uuid4(), uuid4()
        created_at = datetime.now(timezone.utc)
        with db.engine.begin() as connection:
            metadata = sa.MetaData()
            rules = sa.Table("rules", metadata, autoload_with=connection)
            incidents = sa.Table("incidents", metadata, autoload_with=connection)
            actions = sa.Table("incident_actions", metadata, autoload_with=connection)
            audit_logs = sa.Table("audit_logs", metadata, autoload_with=connection)
            connection.execute(rules.insert().values(
                id=rule_id.hex,
                org_id=organisation.id.hex,
                site_id=site.id.hex,
                name="Legacy rule",
                event_type="restricted_zone_intrusion",
                zone_json={"polygon": [
                    {"x": 0, "y": 0}, {"x": 1, "y": 0}, {"x": 1, "y": 1},
                ]},
                persistence_s=10.0,
                cooldown_s=60.0,
                time_window_json={"start": "22:00", "end": "06:00"},
                priority="medium",
                enabled=True,
                created_at=created_at,
                updated_at=created_at,
            ))
            connection.execute(incidents.insert().values(
                id=incident_id.hex,
                short_code="MIG1",
                org_id=organisation.id.hex,
                site_id=site.id.hex,
                source_id=None,
                video_asset_id=None,
                type="restricted_zone_intrusion",
                priority="medium",
                priority_reason="Migration test",
                status="new",
                review_label=None,
                owner_user_id=None,
                dedupe_group_key=None,
                related_incident_ids_json=None,
                created_at=created_at,
                updated_at=created_at,
                closed_at=None,
            ))
            connection.execute(actions.insert().values(
                incident_id=incident_id.hex,
                user_id=user.id.hex,
                action_type="created",
                from_value=None,
                to_value="new",
                payload_json={"rule_id": str(rule_id)},
                created_at=created_at,
            ))
            connection.execute(audit_logs.insert(), [
                {
                    "id": legacy_login_id.hex,
                    "org_id": None,
                    "user_id": None,
                    "action": "login_failed",
                    "object_type": "auth",
                    "object_id": "unknown",
                    "details_json": {
                        "reason": "Unknown account for operator@example.test",
                        "access_token": "must-not-survive",
                    },
                    "ip": "127.0.0.1",
                    "created_at": created_at,
                },
                {
                    "id": legacy_admin_id.hex,
                    "org_id": organisation.id.hex,
                    "user_id": user.id.hex,
                    "action": "admin_bootstrapped",
                    "object_type": "user",
                    "object_id": str(user.id),
                    "details_json": {"role": "admin"},
                    "ip": None,
                    "created_at": created_at,
                },
            ])
        db.session.commit()

        command.upgrade(config, "head")
        command.check(config)
        with db.engine.connect() as connection:
            metadata = sa.MetaData()
            rules = sa.Table("rules", metadata, autoload_with=connection)
            incidents = sa.Table("incidents", metadata, autoload_with=connection)
            audit_logs = sa.Table("audit_logs", metadata, autoload_with=connection)
            rule = connection.execute(
                sa.select(rules.c.version, rules.c.time_window_json)
                .where(rules.c.id == rule_id.hex)
            ).one()
            incident = connection.execute(
                sa.select(
                    incidents.c.rule_id,
                    incidents.c.rule_version,
                    incidents.c.priority_factors_json,
                ).where(incidents.c.id == incident_id.hex)
            ).one()
            snapshot_count = connection.execute(sa.text(
                "SELECT COUNT(*) FROM rule_versions WHERE rule_id = :rule_id"
            ), {"rule_id": rule_id.hex}).scalar_one()
            login_event = connection.execute(
                sa.select(audit_logs).where(
                    audit_logs.c.action == "login_failed",
                    audit_logs.c.object_type == "auth",
                )
            ).one()
            admin_event = connection.execute(
                sa.select(audit_logs).where(
                    audit_logs.c.action == "permission_change",
                    audit_logs.c.object_type == "user",
                )
            ).one()

        assert rule.version == 1
        assert rule.time_window_json == {
            "days": list(range(7)),
            "from": "22:00",
            "to": "06:00",
        }
        assert str(incident.rule_id).replace("-", "") == rule_id.hex
        assert incident.rule_version == 1
        assert incident.priority_factors_json is None
        assert snapshot_count == 1
        assert isinstance(login_event.id, int)
        assert login_event.org_id == SYSTEM_AUDIT_ORG_ID.hex
        assert login_event.details_json == {
            "reason_length": len("Unknown account for operator@example.test")
        }
        assert admin_event.details_json["legacy_action"] == "admin_bootstrapped"
        assert not {"access_token", "reason"} & set(login_event.details_json)

        with pytest.raises(IntegrityError):
            with db.engine.begin() as connection:
                connection.execute(
                    audit_logs.update()
                    .where(audit_logs.c.id == login_event.id)
                    .values(action="logout")
                )
        with pytest.raises(IntegrityError):
            with db.engine.begin() as connection:
                connection.execute(
                    audit_logs.delete().where(audit_logs.c.id == login_event.id)
                )
        unreferenced_incident = Incident(
            org_id=organisation.id,
            site_id=site.id,
            type="restricted_zone_intrusion",
            priority="medium",
            priority_reason="Delete guard test.",
        )
        db.session.add(unreferenced_incident)
        db.session.commit()
        with pytest.raises(IntegrityError):
            with db.engine.begin() as connection:
                connection.execute(
                    incidents.delete().where(
                        incidents.c.id == unreferenced_incident.id.hex
                    )
                )

        command.downgrade(config, "0012_evidence_action_history")
        with db.engine.connect() as connection:
            metadata = sa.MetaData()
            rules = sa.Table("rules", metadata, autoload_with=connection)
            legacy_window = connection.execute(
                sa.select(rules.c.time_window_json)
                .where(rules.c.id == rule_id.hex)
            ).scalar_one()
            metadata = sa.MetaData()
            legacy_audit_logs = sa.Table(
                "audit_logs", metadata, autoload_with=connection
            )
            legacy_event = connection.execute(
                sa.select(legacy_audit_logs).where(
                    legacy_audit_logs.c.action == "login_failed",
                    legacy_audit_logs.c.object_type == "auth",
                )
            ).one()
        assert legacy_window == {"start": "22:00", "end": "06:00"}
        assert legacy_event.org_id is None
        assert legacy_event.details_json == {
            "reason_length": len("Unknown account for operator@example.test")
        }

        command.upgrade(config, "head")
        with db.engine.begin() as connection:
            connection.execute(
                sa.text("UPDATE rules SET version = 2 WHERE id = :rule_id"),
                {"rule_id": rule_id.hex},
            )
        try:
            command.downgrade(config, "0012_evidence_action_history")
        except RuntimeError as error:
            assert "updates that would be discarded" in str(error)
        else:
            raise AssertionError("Downgrade discarded rule-version history.")
