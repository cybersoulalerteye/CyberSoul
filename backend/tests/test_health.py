"""Smoke coverage for the health endpoint contract."""

from datetime import date

from flask.testing import FlaskClient
import pytest

from app import create_app
from app.config import config_for_environment


def test_health_reports_database_status(client: FlaskClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.get_json() == {
        "status": "ok",
        "version": "0.1.0",
        "db": "ok",
    }


def test_unknown_route_uses_error_envelope(client: FlaskClient) -> None:
    response = client.get("/api/does-not-exist")

    assert response.status_code == 404
    payload = response.get_json()
    assert payload["error"]["code"] == "not_found"
    assert isinstance(payload["error"]["message"], str)
    assert payload["error"]["details"] == {}


def test_app_factory_requires_secret_key() -> None:
    with pytest.raises(RuntimeError, match="SECRET_KEY is required"):
        create_app({"SECRET_KEY": None})


def test_app_factory_rejects_invalid_worker_configuration() -> None:
    with pytest.raises(RuntimeError, match="WORKER_MAX_ATTEMPTS"):
        create_app({"SECRET_KEY": "test-only-secret", "WORKER_MAX_ATTEMPTS": 0})


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({"SQLALCHEMY_DATABASE_URI": "not-a-supported-dialect://database"}, "DATABASE_URL"),
        ({"DETECTOR_BACKEND": "yolo", "DETECTOR_MODEL_PATH": ""}, "DETECTOR_MODEL_PATH"),
    ],
)
def test_app_factory_rejects_invalid_service_configuration(
    config: dict, message: str,
) -> None:
    with pytest.raises(RuntimeError, match=message):
        create_app({"SECRET_KEY": "test-only-secret", **config})


def test_production_environment_is_not_supported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLASK_ENV", "production")

    with pytest.raises(RuntimeError, match="development, test, pilot"):
        config_for_environment()


def test_pilot_environment_requires_postgresql() -> None:
    with pytest.raises(RuntimeError, match="must use PostgreSQL"):
        create_app({
            "FLASK_ENV": "pilot",
            "SECRET_KEY": "test-only-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///pilot.sqlite3",
        })


def test_pilot_accepts_postgresql_url_without_connecting() -> None:
    app = create_app({
        "FLASK_ENV": "pilot",
        "SECRET_KEY": "test-only-secret",
        "SQLALCHEMY_DATABASE_URI": (
            "postgresql+psycopg://alerteye:test-password@localhost/alerteye"
        ),
    })

    assert app.config["FLASK_ENV"] == "pilot"
    assert app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg://")


def test_security_posture_reports_unverified_deployment_controls_as_required(
    client: FlaskClient,
) -> None:
    response = client.get("/api/security/posture")

    assert response.status_code == 200
    payload = response.get_json()
    controls = {item["id"]: item["status"] for item in payload["controls"]}
    assert payload["status"] == "REQUIRED"
    assert controls["password_hashing"] == "CONFIGURED"
    assert controls["tls_termination"] == "REQUIRED"
    assert controls["backup_restore"] == "REQUIRED"
    assert controls["organization_tenancy"] == "REQUIRED"
    assert controls["audit_db_privileges"] == "REQUIRED"


def test_security_posture_uses_current_deployment_attestations(
    client: FlaskClient,
) -> None:
    client.application.config["TLS_TERMINATED"] = True
    client.application.config["BACKUP_RESTORE_LAST_TEST"] = date.today().isoformat()

    response = client.get("/api/security/posture")

    controls = {item["id"]: item["status"] for item in response.get_json()["controls"]}
    assert controls["tls_termination"] == "CONFIGURED"
    assert controls["backup_restore"] == "CONFIGURED"
