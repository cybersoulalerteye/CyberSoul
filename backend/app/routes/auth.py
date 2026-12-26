"""HTTP endpoints for cookie sessions, user management, and access guards."""

from collections import defaultdict, deque
from functools import wraps
import json
from threading import Lock
from time import monotonic, time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID

from flask import Blueprint, current_app, g, jsonify, request, session
from sqlalchemy import select
from ..errors import ApiError
from ..extensions import db
from ..models import User
from ..pagination import encode_cursor
from ..repositories.auth import SiteRepository, UserRepository
from ..schemas.incidents import IncidentSearch
from ..services.incidents import IncidentService
from ..schemas.auth import (
    ChangePasswordRequest,
    CreateUserRequest,
    GoogleLoginRequest,
    LoginRequest,
    PatchUserRequest,
    ResendVerificationRequest,
    RegisterRequest,
    VerifyEmailRequest,
)
from ..services.auth import AuthService
from ..services.authorization import AuthorizationService
from .validation import validate_request

auth_blueprint = Blueprint("auth", __name__)
users_blueprint = Blueprint("users", __name__)

_attempts: dict[str, deque[float]] = defaultdict(deque)
_attempt_lock = Lock()
_WINDOW_SECONDS = 15 * 60
_ATTEMPT_LIMIT = 5


def _start_session(user: User) -> dict:
    session.clear()
    session["user_id"] = str(user.id)
    session.permanent = True
    return {"authenticated": True, **AuthService(db.session).public_user(user)}


def _auth_service() -> AuthService:
    return AuthService(
        db.session,
        otp_secret=str(current_app.config["SECRET_KEY"]),
        smtp_config={
            "host": current_app.config.get("SMTP_HOST", ""),
            "port": current_app.config.get("SMTP_PORT", 587),
            "sender": current_app.config.get("SMTP_SENDER", ""),
            "username": current_app.config.get("SMTP_USERNAME", ""),
            "password": current_app.config.get("SMTP_PASSWORD", ""),
            "use_ssl": current_app.config.get("SMTP_USE_SSL", False),
            "starttls": current_app.config.get("SMTP_STARTTLS", True),
        },
    )


def _verify_google_credential(credential: str, client_id: str) -> dict[str, str]:
    """Ask Google's tokeninfo endpoint to verify the browser ID token."""
    url = "https://oauth2.googleapis.com/tokeninfo?" + urlencode({"id_token": credential})
    try:
        with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=5) as response:
            claims = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        raise ApiError("invalid_google_credential", "Google sign-in could not be verified.", 401) from exc
    if not isinstance(claims, dict):
        raise ApiError("invalid_google_credential", "Google sign-in could not be verified.", 401)

    try:
        expires_at = float(claims.get("exp", "0"))
    except (TypeError, ValueError):
        expires_at = 0
    email_verified = claims.get("email_verified")
    verified_email = email_verified is True or email_verified == "true"
    if (
        claims.get("aud") != client_id
        or claims.get("iss") not in {"accounts.google.com", "https://accounts.google.com"}
        or expires_at <= time()
        or not verified_email
        or not isinstance(claims.get("email"), str)
        or not isinstance(claims.get("sub"), str)
        or not claims["sub"].strip()
    ):
        raise ApiError("invalid_google_credential", "Google sign-in could not be verified.", 401)
    return {"email": claims["email"], "sub": claims["sub"]}


def _client_ip() -> str | None:
    # Do not trust forwarded headers unless the deployment configures a trusted proxy.
    return request.remote_addr


def _is_limited(ip: str | None) -> bool:
    now = monotonic()
    key = ip or "unknown"
    with _attempt_lock:
        attempts = _attempts[key]
        while attempts and now - attempts[0] >= _WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= _ATTEMPT_LIMIT:
            return True
        return False


def _record_failed_attempt(ip: str | None) -> None:
    now = monotonic()
    with _attempt_lock:
        key = ip or "unknown"
        attempts = _attempts[key]
        attempts.append(now)
        while len(attempts) > _ATTEMPT_LIMIT:
            attempts.popleft()
        while len(_attempts) > 10000:
            oldest_key = next(iter(_attempts))
            if oldest_key == key and len(_attempts) > 1:
                oldest_key = next(item for item in _attempts if item != key)
            _attempts.pop(oldest_key, None)


def _clear_failed_attempts(ip: str | None) -> None:
    with _attempt_lock:
        _attempts.pop(ip or "unknown", None)


def _authorization() -> AuthorizationService:
    return AuthorizationService(UserRepository(db.session), SiteRepository(db.session))


def require_role(*roles: str):
    """Require a signed-in user with one of the named roles."""
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            _authorization().require_role(g.get("current_user"), set(roles))
            return view(*args, **kwargs)
        return wrapped
    return decorate


def require_site_scope(view):
    """For routes with a site_id, ensure the current user is assigned to it."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = g.get("current_user")
        site_id = kwargs.get("site_id") or request.args.get("site_id")
        if site_id is None:
            raise ApiError("validation_error", "A site_id is required.", 400)
        try:
            site_id = UUID(str(site_id))
        except ValueError as exc:
            raise ApiError("validation_error", "site_id must be a UUID.", 400) from exc
        g.allowed_site_ids = _authorization().require_site(user, site_id)
        return view(*args, **kwargs)
    return wrapped


def _find_org_user(user_id: UUID, org_id: UUID) -> User | None:
    return db.session.scalar(select(User).where(User.id == user_id, User.org_id == org_id))


@auth_blueprint.post("/login")
def login():
    payload = validate_request(LoginRequest, request.get_json(silent=True))
    ip = _client_ip()
    if _is_limited(ip):
        # Record throttled attempts without identifying the submitted email.
        AuthService(db.session).record_event(action="login_failure", object_type="auth",
            object_id="unknown", user_id=None, org_id=None, ip=ip,
            details={"failure_code": "rate_limited"})
        raise ApiError("login_throttled", "Too many sign-in attempts. Try again later.", 429)
    try:
        user = AuthService(db.session).authenticate(str(payload.email).lower(), payload.password, ip)
    except ApiError as error:
        if error.code == "invalid_credentials":
            _record_failed_attempt(ip)
        raise
    _clear_failed_attempts(ip)
    return jsonify(_start_session(user))


@auth_blueprint.post("/register")
def register():
    payload = validate_request(RegisterRequest, request.get_json(silent=True))
    user = _auth_service().register_organisation(
        payload.organisation_name, str(payload.email), payload.password, _client_ip()
    )
    return jsonify({"verification_required": True, "email": user.email}), 202


@auth_blueprint.post("/verify-email")
def verify_email():
    payload = validate_request(VerifyEmailRequest, request.get_json(silent=True))
    user = _auth_service().verify_email(str(payload.email), payload.code, _client_ip())
    return jsonify(_start_session(user))


@auth_blueprint.post("/verification/resend")
def resend_verification():
    payload = validate_request(ResendVerificationRequest, request.get_json(silent=True))
    _auth_service().resend_verification(str(payload.email), _client_ip())
    return jsonify({"accepted": True}), 202


@auth_blueprint.get("/google/config")
def google_config():
    return jsonify({"enabled": bool(current_app.config.get("GOOGLE_CLIENT_ID"))})


@auth_blueprint.post("/google")
def google_login():
    client_id = str(current_app.config.get("GOOGLE_CLIENT_ID") or "").strip()
    if not client_id:
        raise ApiError("google_signin_unavailable", "Google sign-in is not configured.", 503)
    payload = validate_request(GoogleLoginRequest, request.get_json(silent=True))
    claims = _verify_google_credential(payload.credential, client_id)
    user = AuthService(db.session).authenticate_google(
        email=claims["email"], google_sub=claims["sub"],
        organisation_name=payload.organisation_name, ip=_client_ip(),
    )
    return jsonify(_start_session(user))


@auth_blueprint.post("/logout")
def logout():
    user = g.get("current_user")
    if user:
        AuthService(db.session).record_event(action="logout", object_type="auth", object_id=str(user.id),
            user_id=user.id, org_id=user.org_id, ip=_client_ip())
    session.clear()
    return jsonify({"authenticated": False})


@auth_blueprint.get("/me")
@require_role("admin", "manager", "operator", "viewer")
def me():
    return jsonify(AuthService(db.session).public_user(g.current_user))


@auth_blueprint.post("/change-password")
@require_role("admin", "manager", "operator", "viewer")
def change_password():
    payload = validate_request(ChangePasswordRequest, request.get_json(silent=True))
    AuthService(db.session).change_password(g.current_user, payload.current, payload.new, _client_ip())
    return jsonify({"changed": True})


@users_blueprint.get("")
@require_role("admin")
def list_users():
    return jsonify({"users": AuthService(db.session).list_users(g.current_user)})


@users_blueprint.post("")
@require_role("admin")
def create_user():
    payload = validate_request(CreateUserRequest, request.get_json(silent=True))
    service = _auth_service()
    user = service.create_user(g.current_user, str(payload.email), payload.password,
                               payload.role, set(payload.site_ids), _client_ip())
    return jsonify(service.public_user(user)), 201


@users_blueprint.get("/<uuid:user_id>")
@require_role("admin", "manager", "operator", "viewer")
def get_user(user_id: UUID):
    actor = g.current_user
    if actor.id != user_id and actor.role != "admin":
        raise ApiError("forbidden", "You do not have permission to access this resource.", 403)
    user = _find_org_user(user_id, actor.org_id)
    if user is None:
        raise ApiError("not_found", "User not found.", 404)
    return jsonify(AuthService(db.session).public_user(user))


@users_blueprint.patch("/<uuid:user_id>")
@require_role("admin")
def patch_user(user_id: UUID):
    payload = validate_request(PatchUserRequest, request.get_json(silent=True))
    if payload.role is None and payload.active is None and payload.site_ids is None:
        raise ApiError("validation_error", "At least one field is required.", 400)
    actor = g.current_user
    target = _find_org_user(user_id, actor.org_id)
    if target is None:
        raise ApiError("not_found", "User not found.", 404)
    target = AuthService(db.session).update_user(actor, target, payload.role, payload.active,
        set(payload.site_ids) if payload.site_ids is not None else None, _client_ip())
    return jsonify(AuthService(db.session).public_user(target))


@auth_blueprint.get("/sites/<uuid:site_id>/incidents")
@require_site_scope
def scoped_incidents(site_id: UUID):
    """Return incidents only from a site the current user may access."""
    filters = validate_request(IncidentSearch, request.args.to_dict())
    incidents = IncidentService(db.session).list_incidents(
        g.allowed_site_ids,
        status=filters.status,
        label=filters.label,
        priority=filters.priority,
        site=site_id,
        query=filters.q,
        from_=filters.from_,
        to=filters.to,
        limit=filters.limit + 1,
        cursor=filters.cursor,
    )
    has_more = len(incidents) > filters.limit
    page = incidents[:filters.limit]
    next_cursor = (
        encode_cursor(page[-1].created_at, page[-1].id)
        if has_more and page else None
    )
    return jsonify({
        "incidents": [{
            "id": row.short_code,
            "site_id": str(row.site_id),
            "type": row.type,
            "priority": row.priority,
            "status": row.status,
        } for row in page],
        "next_cursor": next_cursor,
        "page_size": filters.limit,
    })
