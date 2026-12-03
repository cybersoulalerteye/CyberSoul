"""Authentication, user, site assignment, and audit data access."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import AuditLog, Site, User, UserSite
from .base import BaseRepository


class UserRepository(BaseRepository[User]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, User)

    def by_email(self, email: str) -> User | None:
        matches = list(self.session.scalars(
            select(User).where(func.lower(User.email) == email.strip().lower()).limit(2)
        ))
        return matches[0] if len(matches) == 1 else None

    def in_org(self, org_id: UUID) -> list[User]:
        return list(self.session.scalars(select(User).where(User.org_id == org_id).order_by(User.email)))

    def assignments(self, user_id: UUID) -> list[Site]:
        return list(self.session.scalars(
            select(Site).join(UserSite, UserSite.site_id == Site.id)
            .join(User, User.id == UserSite.user_id)
            .where(UserSite.user_id == user_id, Site.org_id == User.org_id)
            .order_by(Site.name)
        ))

    def assigned_site_ids(self, user_id: UUID) -> set[UUID]:
        return set(self.session.scalars(
            select(UserSite.site_id).join(User, User.id == UserSite.user_id)
            .join(Site, Site.id == UserSite.site_id)
            .where(UserSite.user_id == user_id, Site.org_id == User.org_id)
        ))

    def assign_sites(self, user_id: UUID, site_ids: set[UUID]) -> None:
        self.session.execute(UserSite.__table__.delete().where(UserSite.user_id == user_id))
        self.session.add_all(UserSite(user_id=user_id, site_id=site_id) for site_id in site_ids)


class SiteRepository(BaseRepository[Site]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, Site)

    def in_org(self, org_id: UUID) -> list[Site]:
        return list(self.session.scalars(select(Site).where(Site.org_id == org_id).order_by(Site.name)))


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self, *, action: str, object_type: str, object_id: str,
        user_id: UUID | None, org_id: UUID | None, ip: str | None,
        details: dict | None = None,
    ) -> None:
        # Keep the public audit taxonomy stable while retaining the legacy
        # event name for detail during the prototype migration.
        normalized = {
            "login_success": "login", "login_failure": "login_failed",
            "incident.status_changed": "resolve" if (details or {}).get("to") == "resolved" else "status_change",
            "incident.assigned": "assign",
            "incident.escalated": "status_change", "incident.created": "view",
            "incident.labeled": "view", "incident.noted": "view",
            "incident.related_linked": "view", "incident.exported": "export",
            "evidence.uploaded": "view", "evidence.deleted": "delete_request",
            "processing_job.queued": "view", "processing_job.retry_requested": "view",
            "rule.created": "permission_change", "rule.updated": "permission_change",
            "password_changed": "permission_change", "user_created": "permission_change",
            "role_changed": "permission_change", "site_assignments_changed": "permission_change",
            "user_active_changed": "permission_change",
        }.get(action, action)
        allowed = {"view", "export", "status_change", "assign", "resolve", "delete_request",
                   "footage_view", "footage_export", "retention_change", "permission_change",
                   "login", "logout", "login_failed", "handover_ack"}
        if normalized not in allowed:
            normalized = "view"
        if action != normalized:
            details = {**(details or {}), "legacy_action": action}
        self.session.add(AuditLog(
            org_id=org_id, user_id=user_id, action=normalized,
            object_type=object_type, object_id=object_id,
            details_json=details or {}, ip=ip,
        ))
