"""Authentication, user, site assignment, and audit data access."""

import re
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from ..models import AuditLog, Organisation, Site, User, UserSite
from .base import BaseRepository

SYSTEM_AUDIT_ORG_ID = UUID("00000000-0000-0000-0000-000000000001")
SYSTEM_AUDIT_ORG_NAME = "System Audit Events"
AUDIT_ACTIONS = frozenset({
    "view", "export", "status_change", "assign", "resolve", "delete_request",
    "footage_view", "footage_export", "retention_change", "permission_change",
    "login", "logout", "login_failed", "handover_ack",
})
AUDIT_OBJECT_TYPES = frozenset({
    "incident", "evidence", "user", "rule", "source", "site", "org",
    "handover", "auth",
})
_ACTION_MAP = {
    "admin_bootstrapped": "permission_change",
    "evidence.uploaded": "status_change",
    "evidence.deleted": "delete_request",
    "incident.assigned": "assign",
    "incident.created": "status_change",
    "incident.escalated": "status_change",
    "incident.exported": "export",
    "incident.labeled": "status_change",
    "incident.noted": "status_change",
    "incident.related_linked": "status_change",
    "incident.status_changed": "status_change",
    "login_failure": "login_failed",
    "login_success": "login",
    "password_changed": "permission_change",
    "processing_job.completed": "status_change",
    "processing_job.failed": "status_change",
    "processing_job.queued": "status_change",
    "processing_job.retry_queued": "status_change",
    "processing_job.retry_requested": "status_change",
    "role_changed": "permission_change",
    "rule.created": "permission_change",
    "rule.updated": "permission_change",
    "site_assignments_changed": "permission_change",
    "user_active_changed": "permission_change",
    "user_created": "permission_change",
    "email_verification_requested": "permission_change",
    "email_verified": "permission_change",
}
_OBJECT_TYPE_MAP = {
    "audit_export": "org",
    "evidence_deletion_request": "evidence",
    "incident_export": "incident",
    "processing_job": "evidence",
    "video_asset": "evidence",
}
_SENSITIVE_DETAIL_KEYS = {
    "access_token", "approval_reason", "authorization", "contact",
    "email", "media_path", "note", "password", "password_hash",
    "phone", "public_url", "recipient", "recipient_email",
    "recipient_phone", "reason", "refresh_token", "request_reason",
    "secret", "storage_key", "storage_path", "token", "url",
}
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_SENSITIVE_VALUE_RE = re.compile(
    r"\bBearer\s+\S+|https?://\S+|(?:[A-Za-z]:[\\/]|/(?:[^/\s]+/)+)\S+",
    re.IGNORECASE,
)


def _validate_audit_details(value: object, location: str = "details") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key).lower()
            if normalized_key in _SENSITIVE_DETAIL_KEYS:
                raise ValueError(f"{location} contains a prohibited field.")
            _validate_audit_details(item, f"{location}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _validate_audit_details(item, f"{location}[{index}]")
    elif isinstance(value, str) and (
        _EMAIL_RE.search(value) or _SENSITIVE_VALUE_RE.search(value)
    ):
        raise ValueError(f"{location} contains prohibited sensitive data.")


class UserRepository(BaseRepository[User]):
    def __init__(self, session: Session) -> None:
        super().__init__(session, User)

    def by_email(self, email: str) -> User | None:
        matches = list(self.session.scalars(
            select(User).where(func.lower(User.email) == email.strip().lower()).limit(2)
        ))
        return matches[0] if len(matches) == 1 else None

    def in_org(self, org_id: UUID) -> list[User]:
        return list(self.session.scalars(
            select(User).options(load_only(
                User.id, User.org_id, User.email, User.role, User.is_active
            )).where(User.org_id == org_id).order_by(User.email)
        ))

    def assignments(self, user_id: UUID) -> list[Site]:
        return list(self.session.scalars(
            select(Site).join(UserSite, UserSite.site_id == Site.id)
            .join(User, User.id == UserSite.user_id)
            .where(UserSite.user_id == user_id, Site.org_id == User.org_id)
            .options(load_only(Site.id, Site.org_id, Site.name))
            .order_by(Site.name)
        ))

    def assignments_for_users(self, user_ids: set[UUID]) -> dict[UUID, list[Site]]:
        assignments: dict[UUID, list[Site]] = {}
        if not user_ids:
            return assignments
        rows = self.session.execute(
            select(UserSite.user_id, Site)
            .join(User, User.id == UserSite.user_id)
            .join(Site, Site.id == UserSite.site_id)
            .where(UserSite.user_id.in_(user_ids), Site.org_id == User.org_id)
            .options(load_only(Site.id, Site.org_id, Site.name))
            .order_by(Site.name)
        )
        for user_id, site in rows:
            assignments.setdefault(user_id, []).append(site)
        return assignments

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
        return list(self.session.scalars(
            select(Site).options(load_only(Site.id, Site.org_id, Site.name))
            .where(Site.org_id == org_id).order_by(Site.name)
        ))


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self, *, action: str, object_type: str, object_id: str | None,
        user_id: UUID | None, org_id: UUID | None, ip: str | None,
        details: dict | None = None,
    ) -> None:
        normalized_action = action
        if action not in AUDIT_ACTIONS:
            normalized_action = _ACTION_MAP.get(action, "")
            if not normalized_action:
                raise ValueError(f"Unsupported audit action: {action}")
        details_payload = dict(details or {})
        if action == "incident.status_changed":
            normalized_action = (
                "resolve" if details_payload.get("to") == "resolved" else "status_change"
            )
        if normalized_action != action:
            details_payload.setdefault("legacy_action", action)

        normalized_object_type = object_type
        if object_type not in AUDIT_OBJECT_TYPES:
            normalized_object_type = _OBJECT_TYPE_MAP.get(object_type, "")
            if not normalized_object_type:
                raise ValueError(f"Unsupported audit object type: {object_type}")
            details_payload.setdefault("legacy_object_type", object_type)

        if org_id is None:
            if normalized_action != "login_failed" or normalized_object_type != "auth":
                raise ValueError("Audit records require an organisation.")
            if self.session.get(Organisation, SYSTEM_AUDIT_ORG_ID) is None:
                raise RuntimeError(
                    "Reserved system audit organisation is missing; apply database migrations."
                )
            org_id = SYSTEM_AUDIT_ORG_ID
        if object_id is not None and len(object_id) > 100:
            raise ValueError("Audit object_id must not exceed 100 characters.")
        _validate_audit_details(details_payload)
        self.session.add(AuditLog(
            org_id=org_id, user_id=user_id, action=normalized_action,
            object_type=normalized_object_type, object_id=object_id,
            details_json=details_payload or None, ip=ip,
        ))
