"""Coverage for organisation, user, site, and site-scope schema rules."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import CheckConstraint, inspect, text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Incident, Organisation, Rule, Site, User, UserSite
from app.repositories.auth import UserRepository
from app.services.auth import AuthService


def test_email_uniqueness_is_case_insensitive_within_organisation(app) -> None:
    with app.app_context():
        db.create_all()
        first_org = Organisation(name="First")
        second_org = Organisation(name="Second")
        db.session.add_all([first_org, second_org])
        db.session.flush()
        db.session.add_all([
            User(
                org_id=first_org.id,
                email="operator@example.test",
                password_hash="hash",
                role="operator",
            ),
            User(
                org_id=second_org.id,
                email="operator@example.test",
                password_hash="hash",
                role="operator",
            ),
        ])
        db.session.commit()
        assert all(user.is_active for user in db.session.query(User).all())
        assert UserRepository(db.session).by_email(" OPERATOR@example.test ") is None

        db.session.add(User(
            org_id=first_org.id,
            email="OPERATOR@example.test",
            password_hash="hash",
            role="operator",
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        db.drop_all()


def test_user_role_values_have_a_database_check_constraint(app) -> None:
    role_checks = [
        constraint
        for constraint in User.__table__.constraints
        if isinstance(constraint, CheckConstraint)
        and constraint.name == "user_role"
    ]

    assert len(role_checks) == 1
    check_sql = str(role_checks[0].sqltext)
    assert "users.role IN" in check_sql
    assert User.__table__.c.role.type.enums == ["admin", "manager", "operator", "viewer"]


def test_incident_uuid_identity_and_database_constraints(app) -> None:
    with app.app_context():
        db.create_all()
        organisation = Organisation(name="Incident schema test")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="HQ")
        db.session.add(site)
        db.session.flush()
        incident = Incident(
            org_id=organisation.id, site_id=site.id,
            type="restricted_zone_intrusion", priority="medium",
            priority_reason="Review required.",
        )
        db.session.add(incident)
        db.session.commit()

        assert isinstance(incident.id, UUID)
        assert incident.short_code
        short_code_index = next(
            item for item in inspect(db.engine).get_indexes("incidents")
            if item["name"] == "ix_incidents_short_code"
        )
        assert short_code_index["unique"] == 1
        assert Incident.__table__.c.priority_reason.nullable is False
        assert db.session.execute(text(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'trigger' AND tbl_name = 'incidents'"
        )).all() == []

        db.session.add(Incident(
            org_id=organisation.id, site_id=site.id, short_code=incident.short_code,
            type="restricted_zone_intrusion", priority="medium",
            priority_reason="Duplicate code.",
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        db.session.add(Incident(
            org_id=organisation.id, site_id=site.id, type="intrusion",
            priority="medium", priority_reason="Unsupported type.",
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        db.session.add(Incident(
            org_id=organisation.id, site_id=site.id,
            type="restricted_zone_intrusion", priority="medium",
            priority_reason=None,
        ))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        db.drop_all()


def test_cursor_pagination_indexes_exist_on_models(app) -> None:
    with app.app_context():
        db.create_all()

        incident_indexes = {
            item["name"]: item["column_names"]
            for item in inspect(db.engine).get_indexes("incidents")
        }
        audit_indexes = {
            item["name"]: item["column_names"]
            for item in inspect(db.engine).get_indexes("audit_logs")
        }

        assert incident_indexes["ix_incidents_site_created_id"] == [
            "site_id", "created_at", "id"
        ]
        assert audit_indexes["ix_audit_logs_org_created_id"] == [
            "org_id", "created_at", "id"
        ]
        db.drop_all()


def test_site_names_are_unique_per_organisation(app) -> None:
    with app.app_context():
        db.create_all()
        first_org = Organisation(name="First")
        second_org = Organisation(name="Second")
        db.session.add_all([first_org, second_org])
        db.session.flush()
        first_site = Site(org_id=first_org.id, name="HQ")
        second_site = Site(org_id=second_org.id, name="HQ")
        db.session.add_all([first_site, second_site])
        db.session.commit()
        assert first_site.timezone == "Asia/Kolkata"
        assert second_site.timezone == "Asia/Kolkata"

        db.session.add(Site(org_id=first_org.id, name="HQ"))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        db.drop_all()


@pytest.mark.parametrize("reference_type", ["rule", "incident"])
def test_assignment_rows_cascade_but_referenced_site_deletion_is_blocked(
    app, reference_type: str,
) -> None:
    with app.app_context():
        db.create_all()
        organisation = Organisation(name="Scope test")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="HQ")
        user = User(
            org_id=organisation.id,
            email=f"user-{uuid4()}@example.test",
            password_hash="hash",
            role="operator",
        )
        db.session.add_all([site, user])
        db.session.flush()
        db.session.add(UserSite(user_id=user.id, site_id=site.id))
        if reference_type == "rule":
            reference = Rule(
                org_id=organisation.id,
                site_id=site.id,
                name="Scope rule",
                event_type="restricted_zone_intrusion",
                zone_json={"polygon": [
                    {"x": 0, "y": 0}, {"x": 1, "y": 0},
                    {"x": 1, "y": 1}, {"x": 0, "y": 1},
                ]},
                priority="high",
                enabled=True,
            )
        else:
            reference = Incident(
                org_id=organisation.id,
                site_id=site.id,
                type="restricted_zone_intrusion",
                priority="high",
                priority_reason="test",
                status="new",
            )
        db.session.add(reference)
        db.session.commit()

        db.session.delete(site)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

        assert db.session.query(Site).filter_by(id=site.id).one()
        if reference_type == "incident":
            with pytest.raises(RuntimeError, match="must be closed, not deleted"):
                db.session.delete(reference)
                db.session.commit()
            db.session.rollback()
            assert db.session.query(Incident).filter_by(id=reference.id).one()
            db.drop_all()
            return
        db.session.delete(reference)
        db.session.commit()
        second_user = User(
            org_id=organisation.id,
            email=f"other-{uuid4()}@example.test",
            password_hash="hash",
            role="operator",
        )
        db.session.add(second_user)
        db.session.flush()
        db.session.add(UserSite(user_id=second_user.id, site_id=site.id))
        db.session.commit()

        db.session.delete(second_user)
        db.session.commit()
        assert db.session.query(UserSite).count() == 1

        third_user = User(
            org_id=organisation.id,
            email=f"third-{uuid4()}@example.test",
            password_hash="hash",
            role="operator",
        )
        db.session.add(third_user)
        db.session.flush()
        db.session.add(UserSite(user_id=third_user.id, site_id=site.id))
        db.session.commit()

        db.session.delete(site)
        db.session.commit()
        assert db.session.query(UserSite).count() == 0
        db.drop_all()


def test_public_user_projection_never_includes_password_hash(app) -> None:
    with app.app_context():
        db.create_all()
        organisation = Organisation(name="Projection test")
        db.session.add(organisation)
        db.session.flush()
        user = User(
            org_id=organisation.id,
            email="operator@example.test",
            password_hash="must-not-leak",
            role="operator",
        )
        db.session.add(user)
        db.session.commit()

        response = AuthService(db.session).public_user(user)

        assert "password_hash" not in response
        assert "must-not-leak" not in str(response)
        db.drop_all()


def test_user_list_keeps_site_scopes_without_exposing_password_hash(app) -> None:
    with app.app_context():
        db.create_all()
        organisation = Organisation(name="User list projection")
        db.session.add(organisation)
        db.session.flush()
        site = Site(org_id=organisation.id, name="Assigned site")
        admin = User(
            org_id=organisation.id,
            email="admin@example.test",
            password_hash="admin-secret-hash",
            role="admin",
        )
        operator = User(
            org_id=organisation.id,
            email="operator@example.test",
            password_hash="operator-secret-hash",
            role="operator",
        )
        db.session.add_all([site, admin, operator])
        db.session.flush()
        db.session.add(UserSite(user_id=operator.id, site_id=site.id))
        db.session.commit()

        users = AuthService(db.session).list_users(admin)
        by_email = {item["email"]: item for item in users}

        assert by_email["admin@example.test"]["sites"] == [{
            "id": str(site.id),
            "name": "Assigned site",
        }]
        assert by_email["operator@example.test"]["sites"] == [{
            "id": str(site.id),
            "name": "Assigned site",
        }]
        assert "password_hash" not in str(users)
        assert "secret-hash" not in str(users)
        db.drop_all()
