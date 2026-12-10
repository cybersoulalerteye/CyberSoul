"""Smoke coverage for the health endpoint contract."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from flask.testing import FlaskClient
import pytest

from app import create_app
from app.config import config_for_environment
from app.services.backup_status import (
    record_backup_success,
    record_media_backup_success,
    record_restore_test_success,
)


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
        ({"BACKUP_MAX_AGE_HOURS": 0}, "BACKUP_MAX_AGE_HOURS"),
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
    assert controls["application_tenant_scoping"] == "CONFIGURED"
    assert controls["postgres_rls"] == "REQUIRED"
    assert controls["postgresql_migrations"] == "REQUIRED"
    assert controls["database_app_role"] == "REQUIRED"
    assert controls["audit_db_privileges"] == "REQUIRED"
    assert controls["connection_pooling"] == "REQUIRED"
    assert controls["slow_query_monitoring"] == "REQUIRED"
    assert controls["retention_schedule"] == "REQUIRED"
    assert controls["integrity_report_schedule"] == "REQUIRED"
    assert controls["encryption_at_rest"] == "REQUIRED"


def test_security_posture_uses_current_deployment_attestations(
    client: FlaskClient, tmp_path: Path,
) -> None:
    client.application.config["TLS_TERMINATED"] = True
    status_file = tmp_path / "backup-status.json"
    client.application.config["BACKUP_STATUS_FILE"] = str(status_file)
    record_backup_success(status_file, "sqlite")
    record_media_backup_success(status_file)
    record_restore_test_success(status_file, date.today())

    response = client.get("/api/security/posture")

    payload = response.get_json()
    controls = {item["id"]: item["status"] for item in payload["controls"]}
    assert controls["tls_termination"] == "CONFIGURED"
    assert controls["backup_restore"] == "CONFIGURED"
    assert payload["backups"]["last_successful_database_backup_at"] is not None
    assert payload["backups"]["last_successful_media_backup_at"] is not None
    assert payload["backups"]["database_backup_engine"] == "sqlite"
    assert payload["backups"]["last_restore_test_at"] == date.today().isoformat()


@pytest.mark.parametrize("stale_field", ["last_backup_at", "last_media_backup_at"])
def test_security_posture_requires_recent_database_and_media_backups(
    client: FlaskClient, tmp_path: Path, stale_field: str,
) -> None:
    status_file = tmp_path / "backup-status.json"
    current_time = datetime.now(timezone.utc).isoformat()
    payload = {
        "last_backup_at": current_time,
        "backup_engine": "sqlite",
        "last_media_backup_at": current_time,
        "last_restore_test_at": date.today().isoformat(),
    }
    payload[stale_field] = (
        datetime.now(timezone.utc) - timedelta(hours=37)
    ).isoformat()
    status_file.write_text(json.dumps(payload), encoding="utf-8")
    client.application.config["BACKUP_STATUS_FILE"] = str(status_file)

    response = client.get("/api/security/posture")

    payload = response.get_json()
    controls = {item["id"]: item["status"] for item in payload["controls"]}
    assert controls["backup_restore"] == "REQUIRED"
    assert payload["backups"]["last_successful_database_backup_at"] is not None
