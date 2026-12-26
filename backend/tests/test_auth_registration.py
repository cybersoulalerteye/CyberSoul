from app.extensions import db
from app.models import Organisation, User


def test_registration_persists_unverified_user_and_otp_verifies_email(app, client, monkeypatch):
    with app.app_context():
        db.create_all()
    captured: dict[str, str] = {}
    monkeypatch.setattr(
        "app.services.auth.send_verification_code",
        lambda **payload: captured.update(payload),
    )

    response = client.post("/api/auth/register", json={
        "organisation_name": "Northwatch Operations",
        "email": "owner@example.com",
        "password": "Strong-Passphrase-123",
    })
    assert response.status_code == 202
    assert response.json["verification_required"] is True
    assert captured["recipient"] == "owner@example.com"
    assert len(captured["code"]) == 6
    assert client.get("/api/auth/me").status_code == 401

    with app.app_context():
        assert db.session.query(Organisation).count() == 1
        user = db.session.query(User).one()
        assert user.email == "owner@example.com"
        assert user.email_verified is False
        assert user.password_hash != "Strong-Passphrase-123"

    verified = client.post("/api/auth/verify-email", json={
        "email": "owner@example.com", "code": captured["code"],
    })
    assert verified.status_code == 200
    assert verified.json["email"] == "owner@example.com"
    assert client.get("/api/auth/me").status_code == 200


def test_registration_rejects_duplicate_email_without_creating_another_org(client, app, monkeypatch):
    with app.app_context():
        db.create_all()

    monkeypatch.setattr("app.services.auth.send_verification_code", lambda **payload: None)
    payload = {
        "organisation_name": "Northwatch Operations",
        "email": "owner@example.com",
        "password": "Strong-Passphrase-123",
    }
    assert client.post("/api/auth/register", json=payload).status_code == 202
    duplicate = {**payload, "organisation_name": "Different Organisation"}
    response = client.post("/api/auth/register", json=duplicate)
    assert response.status_code == 409
    assert response.json["error"]["code"] == "account_exists"
    with app.app_context():
        assert db.session.query(Organisation).count() == 1
        assert db.session.query(User).count() == 1


def test_google_signin_links_verified_identity_and_persists_user(app, client, monkeypatch):
    with app.app_context():
        db.create_all()
    app.config["GOOGLE_CLIENT_ID"] = "test-client-id"
    monkeypatch.setattr(
        "app.routes.auth._verify_google_credential",
        lambda credential, client_id: {"email": "google@example.com", "sub": "google-sub-123"},
    )

    response = client.post("/api/auth/google", json={
        "credential": "x" * 50,
        "organisation_name": "Google Workspace",
    })
    assert response.status_code == 200
    assert response.json["email"] == "google@example.com"
    assert client.get("/api/auth/me").status_code == 200
    with app.app_context():
        user = db.session.query(User).one()
        assert user.google_sub == "google-sub-123"
        assert db.session.query(Organisation).count() == 1


def test_invalid_email_and_weak_password_are_rejected(app, client):
    with app.app_context():
        db.create_all()
    invalid_email = client.post("/api/auth/register", json={
        "organisation_name": "Northwatch",
        "email": "not-an-email",
        "password": "Strong-Passphrase-123",
    })
    weak_password = client.post("/api/auth/register", json={
        "organisation_name": "Northwatch",
        "email": "valid@example.com",
        "password": "alllowercase123",
    })
    assert invalid_email.status_code == 400
    assert weak_password.status_code == 400


def test_google_signin_reports_unconfigured_provider(app, client):
    with app.app_context():
        db.create_all()
    app.config["GOOGLE_CLIENT_ID"] = ""
    assert client.get("/api/auth/google/config").json == {"enabled": False}
    response = client.post("/api/auth/google", json={"credential": "x" * 50})
    assert response.status_code == 503
