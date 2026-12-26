"""Authentication and organization user-management business logic."""

import bcrypt
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from uuid import UUID

from ..errors import ApiError
from ..integrations.email import EmailDeliveryError, send_verification_code
from ..models import Organisation, User
from ..repositories.auth import AuditRepository, SiteRepository, UserRepository

# Public dummy value keeps unknown-account failures on the bcrypt verification path.
_DUMMY_HASH = bcrypt.hashpw(b"unusable-placeholder", bcrypt.gensalt(rounds=12))


class AuthService:
    OTP_TTL = timedelta(minutes=10)
    OTP_RESEND_COOLDOWN = timedelta(seconds=60)
    OTP_MAX_ATTEMPTS = 5

    def __init__(
        self, session: Session, *, otp_secret: str | None = None,
        smtp_config: dict | None = None,
    ) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.sites = SiteRepository(session)
        self.audit = AuditRepository(session)
        self.otp_secret = otp_secret
        self.smtp_config = {
            "host": "",
            "port": 587,
            "sender": "",
            "username": "",
            "password": "",
            "use_ssl": False,
            "starttls": True,
            **(smtp_config or {}),
        }

    @staticmethod
    def hash_password(password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("ascii")

    @staticmethod
    def check_password(password: str, password_hash: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
        except (ValueError, TypeError):
            return False

    def authenticate(self, email: str, password: str, ip: str | None) -> User:
        user = self.users.by_email(email.strip().lower())
        password_valid = self.check_password(password, user.password_hash if user else _DUMMY_HASH.decode("ascii"))
        valid = bool(user and user.is_active and user.email_verified and password_valid)
        self.audit.record(
            action="login_success" if valid else "login_failure",
            object_type="auth",
            object_id=str(user.id) if user is not None and valid else "unknown",
            user_id=user.id if user is not None and valid else None,
            org_id=user.org_id if user is not None else None,
            ip=ip,
        )
        self._commit()
        if user is not None and user.is_active and password_valid and not user.email_verified:
            raise ApiError(
                "email_not_verified",
                "Verify your email address before signing in. Request a new code from the verification page.",
                403,
            )
        if not valid or user is None:
            raise ApiError("invalid_credentials", "Email or password is incorrect.", 401)
        return user

    def register_organisation(
        self, organisation_name: str, email: str, password: str, ip: str | None,
    ) -> User:
        normalized_email = email.strip().lower()
        if self._users_by_email(normalized_email):
            raise ApiError("account_exists", "An account with this email already exists.", 409)
        organisation = Organisation(name=organisation_name.strip())
        self.session.add(organisation)
        try:
            self.session.flush()
            user = User(
                org_id=organisation.id,
                email=normalized_email,
                password_hash=self.hash_password(password),
                email_verified=False,
                role="admin",
                is_active=True,
            )
            self.session.add(user)
            self.session.flush()
            self.audit.record(
                action="user_created", object_type="user", object_id=str(user.id),
                user_id=user.id, org_id=organisation.id, ip=ip,
                details={"role": "admin", "registration_method": "password"},
            )
            self._commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ApiError("account_exists", "An account with this email already exists.", 409) from exc
        self._issue_verification_code(user, ip=ip, allow_cooldown=False)
        return user

    def verify_email(self, email: str, code: str, ip: str | None = None) -> User:
        user = self.users.by_email(email.strip().lower())
        if user is None or user.email_verified:
            raise ApiError("invalid_verification_code", "The verification code is invalid or expired.", 400)
        now = datetime.now(timezone.utc)
        if (
            user.verification_code_hash is None
            or user.verification_expires_at is None
            or user.verification_expires_at <= now
            or user.verification_attempts >= self.OTP_MAX_ATTEMPTS
        ):
            raise ApiError("invalid_verification_code", "The verification code is invalid or expired.", 400)
        expected = self._verification_digest(user, code)
        if not hmac.compare_digest(user.verification_code_hash, expected):
            user.verification_attempts += 1
            if user.verification_attempts >= self.OTP_MAX_ATTEMPTS:
                user.verification_code_hash = None
                user.verification_expires_at = None
            self._commit()
            raise ApiError("invalid_verification_code", "The verification code is invalid or expired.", 400)
        user.email_verified = True
        user.verification_code_hash = None
        user.verification_expires_at = None
        user.verification_attempts = 0
        self.audit.record(
            action="email_verified", object_type="user", object_id=str(user.id),
            user_id=user.id, org_id=user.org_id, ip=ip,
        )
        self._commit()
        return user

    def resend_verification(self, email: str, ip: str | None) -> None:
        user = self.users.by_email(email.strip().lower())
        if user is None or user.email_verified:
            return
        now = datetime.now(timezone.utc)
        if user.verification_sent_at and now - user.verification_sent_at < self.OTP_RESEND_COOLDOWN:
            return
        self._issue_verification_code(user, ip=ip, allow_cooldown=True)

    def _issue_verification_code(
        self, user: User, *, ip: str | None = None, allow_cooldown: bool,
    ) -> None:
        now = datetime.now(timezone.utc)
        if (
            allow_cooldown and user.verification_sent_at
            and now - user.verification_sent_at < self.OTP_RESEND_COOLDOWN
        ):
            return
        code = f"{secrets.randbelow(1_000_000):06d}"
        user.verification_code_hash = self._verification_digest(user, code)
        user.verification_expires_at = now + self.OTP_TTL
        user.verification_sent_at = now
        user.verification_attempts = 0
        self.audit.record(
            action="email_verification_requested", object_type="user",
            object_id=str(user.id), user_id=user.id, org_id=user.org_id, ip=ip,
        )
        self._commit()
        try:
            send_verification_code(recipient=user.email, code=code, **self.smtp_config)
        except EmailDeliveryError as exc:
            raise ApiError(
                "verification_delivery_failed",
                "The account was saved, but the verification email could not be sent. Check SMTP settings and request a new code.",
                503,
            ) from exc

    def _verification_digest(self, user: User, code: str) -> str:
        if not self.otp_secret:
            raise RuntimeError("Email OTP signing key is unavailable.")
        message = f"{user.id}:{code}".encode("utf-8")
        return hmac.new(self.otp_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()

    def authenticate_google(
        self, *, email: str, google_sub: str, organisation_name: str | None,
        ip: str | None,
    ) -> User:
        normalized_email = email.strip().lower()
        user = self.session.scalar(select(User).where(User.google_sub == google_sub))
        if user is None:
            matches = self._users_by_email(normalized_email)
            if len(matches) > 1:
                raise ApiError("account_ambiguous", "This email is linked to multiple organisations. Contact an administrator.", 409)
            user = matches[0] if matches else None

        if user is None:
            if not organisation_name:
                raise ApiError(
                    "registration_required",
                    "Create an AlertEye account before signing in with Google.",
                    409,
                )
            organisation = Organisation(name=organisation_name.strip())
            self.session.add(organisation)
            self.session.flush()
            # A random password hash prevents password authentication for an account
            # created through Google while keeping the existing schema invariant.
            user = User(
                org_id=organisation.id,
                email=normalized_email,
                password_hash=self.hash_password(secrets.token_urlsafe(48)),
                google_sub=google_sub,
                email_verified=True,
                role="admin",
                is_active=True,
            )
            self.session.add(user)
            try:
                self.session.flush()
                self.audit.record(
                    action="user_created", object_type="user", object_id=str(user.id),
                    user_id=user.id, org_id=organisation.id, ip=ip,
                    details={"role": "admin", "registration_method": "google"},
                )
                self.audit.record(
                    action="login_success", object_type="auth", object_id=str(user.id),
                    user_id=user.id, org_id=organisation.id, ip=ip,
                    details={"provider": "google"},
                )
                self._commit()
            except IntegrityError as exc:
                self.session.rollback()
                raise ApiError("account_exists", "An account with this email already exists.", 409) from exc
            return user

        if not user.is_active:
            self.audit.record(
                action="login_failure", object_type="auth", object_id="unknown",
                user_id=None, org_id=None, ip=ip,
            )
            self._commit()
            raise ApiError("invalid_credentials", "Google sign-in could not be completed.", 401)
        if user.google_sub is not None and user.google_sub != google_sub:
            raise ApiError("google_account_conflict", "A different Google account is already linked.", 409)

        user.google_sub = google_sub
        user.email_verified = True
        user.verification_code_hash = None
        user.verification_expires_at = None
        self.audit.record(
            action="login_success", object_type="auth", object_id=str(user.id),
            user_id=user.id, org_id=user.org_id, ip=ip,
            details={"provider": "google"},
        )
        self._commit()
        return user

    def _users_by_email(self, email: str) -> list[User]:
        return list(self.session.scalars(
            select(User).where(func.lower(User.email) == email.strip().lower()).limit(3)
        ))

    def record_event(self, *, action: str, object_type: str, object_id: str,
                     user_id: UUID | None, org_id: UUID | None, ip: str | None,
                     details: dict | None = None) -> None:
        """Record an authentication event from a route through the service layer."""
        self.audit.record(action=action, object_type=object_type, object_id=object_id,
                          user_id=user_id, org_id=org_id, ip=ip, details=details)
        self._commit()

    def change_password(self, user: User, current: str, new: str, ip: str | None) -> None:
        if not self.check_password(current, user.password_hash):
            raise ApiError("invalid_credentials", "Current password is incorrect.", 400)
        user.password_hash = self.hash_password(new)
        self.audit.record(action="password_changed", object_type="user", object_id=str(user.id),
                          user_id=user.id, org_id=user.org_id, ip=ip)
        self._commit()

    def create_user(self, actor: User, email: str, password: str, role: str,
                    site_ids: set[UUID], ip: str | None) -> User:
        self._validate_sites(actor.org_id, site_ids)
        normalized_email = email.strip().lower()
        if self._users_by_email(normalized_email):
            raise ApiError("user_conflict", "A user with these details already exists.", 409)
        user = User(org_id=actor.org_id, email=normalized_email,
                    password_hash=self.hash_password(password), role=role, is_active=True,
                    email_verified=False)
        self.session.add(user)
        try:
            self.session.flush()
            if role in {"operator", "viewer"}:
                self.users.assign_sites(user.id, site_ids)
            self.audit.record(action="user_created", object_type="user", object_id=str(user.id),
                              user_id=actor.id, org_id=actor.org_id, ip=ip,
                              details={"role": role})
            if role in {"operator", "viewer"} and site_ids:
                self.audit.record(action="site_assignments_changed", object_type="user",
                                  object_id=str(user.id), user_id=actor.id,
                                  org_id=actor.org_id, ip=ip,
                                  details={"site_ids": sorted(map(str, site_ids))})
            self._commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ApiError("user_conflict", "A user with these details already exists.", 409) from exc
        self._issue_verification_code(user, ip=ip, allow_cooldown=False)
        return user

    def update_user(self, actor: User, target: User, role: str | None,
                    active: bool | None, site_ids: set[UUID] | None, ip: str | None) -> User:
        if target.org_id != actor.org_id:
            raise ApiError("not_found", "User not found.", 404)
        if target.id == actor.id and ((active is False) or (role is not None and role != "admin")):
            raise ApiError("invalid_user_change", "You cannot remove your own administrator access.", 409)
        old_role = target.role
        old_sites = self.users.assigned_site_ids(target.id)
        if role is not None:
            target.role = role
        if active is not None:
            target.is_active = active
        if target.role in {"admin", "manager"}:
            self.users.assign_sites(target.id, set())
        elif site_ids is not None:
            self._validate_sites(actor.org_id, site_ids)
            self.users.assign_sites(target.id, site_ids)
        self.session.flush()
        new_sites = self.users.assigned_site_ids(target.id)
        if target.role != old_role:
            self.audit.record(action="role_changed", object_type="user", object_id=str(target.id),
                              user_id=actor.id, org_id=actor.org_id, ip=ip,
                              details={"from": old_role, "to": target.role})
        if old_sites != new_sites:
            self.audit.record(action="site_assignments_changed", object_type="user", object_id=str(target.id),
                              user_id=actor.id, org_id=actor.org_id, ip=ip,
                              details={"site_ids": sorted(map(str, new_sites))})
        if active is not None:
            self.audit.record(action="user_active_changed", object_type="user", object_id=str(target.id),
                              user_id=actor.id, org_id=actor.org_id, ip=ip,
                              details={"active": active})
        self._commit()
        return target

    def public_user(self, user: User) -> dict:
        sites = self.sites.in_org(user.org_id) if user.role in {"admin", "manager"} else self.users.assignments(user.id)
        return {"id": str(user.id), "email": user.email, "role": user.role,
                "active": user.is_active,
                "sites": [{"id": str(site.id), "name": site.name} for site in sites]}

    def list_users(self, actor: User) -> list[dict]:
        users = self.users.in_org(actor.org_id)
        assignments = self.users.assignments_for_users({user.id for user in users})
        organisation_sites = self.sites.in_org(actor.org_id)
        return [
            {
                "id": str(user.id),
                "email": user.email,
                "role": user.role,
                "active": user.is_active,
                "sites": [
                    {"id": str(site.id), "name": site.name}
                    for site in (
                        organisation_sites
                        if user.role in {"admin", "manager"}
                        else assignments.get(user.id, [])
                    )
                ],
            }
            for user in users
        ]

    def _validate_sites(self, org_id: UUID, site_ids: set[UUID]) -> None:
        valid = {site.id for site in self.sites.in_org(org_id)}
        if not site_ids.issubset(valid):
            raise ApiError("invalid_site_assignment", "One or more sites are unavailable.", 400)

    def _commit(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
