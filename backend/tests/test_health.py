"""Smoke coverage for the health endpoint contract."""

from flask.testing import FlaskClient
import pytest

from app import create_app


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
