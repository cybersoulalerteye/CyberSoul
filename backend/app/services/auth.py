"""Authentication and organization user-management business logic."""

import bcrypt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from uuid import UUID

from ..errors import ApiError
from ..models import User
from ..repositories.auth import AuditRepository, SiteRepository, UserRepository

# Public dummy value keeps unknown-account failures on the bcrypt verification path.
_DUMMY_HASH = bcrypt.hashpw(b"unusable-placeholder", bcrypt.gensalt(rounds=12))


class AuthService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.sites = SiteRepository(session)
        self.audit = AuditRepository(session)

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
        valid = bool(user and user.is_active and password_valid)
        self.audit.record(
            action="login_success" if valid else "login_failure",
            object_type="auth",
            object_id=str(user.id) if user is not None and valid else "unknown",
            user_id=user.id if user is not None and valid else None,
            org_id=user.org_id if user is not None else None,
            ip=ip,
        )
        self._commit()
        if not valid or user is None:
            raise ApiError("invalid_credentials", "Email or password is incorrect.", 401)
        return user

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
        user = User(org_id=actor.org_id, email=email.strip().lower(),
                    password_hash=self.hash_password(password), role=role, is_active=True)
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
