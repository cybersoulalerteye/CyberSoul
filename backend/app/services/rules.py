"""Rule configuration, tenancy checks, and mutation audit orchestration."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models import Rule, RuleVersion, Site, User
from ..repositories.auth import AuditRepository


class RuleService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    @staticmethod
    def serialize(rule: Rule) -> dict:
        return {
            "id": str(rule.id), "site_id": str(rule.site_id) if rule.site_id else None,
            "name": rule.name, "event_type": rule.event_type,
            "zone": rule.zone_json, "persistence_s": rule.persistence_s,
            "cooldown_s": rule.cooldown_s, "time_window": rule.time_window_json,
            "priority": rule.priority, "enabled": rule.enabled,
            "version": rule.version,
            "created_at": rule.created_at.isoformat(), "updated_at": rule.updated_at.isoformat(),
        }

    @staticmethod
    def snapshot(rule: Rule) -> dict:
        return {
            "id": str(rule.id),
            "org_id": str(rule.org_id),
            "site_id": str(rule.site_id) if rule.site_id else None,
            "name": rule.name,
            "event_type": rule.event_type,
            "zone_json": rule.zone_json,
            "persistence_s": rule.persistence_s,
            "cooldown_s": rule.cooldown_s,
            "time_window_json": rule.time_window_json,
            "priority": rule.priority,
            "enabled": rule.enabled,
            "version": rule.version,
            "created_at": rule.created_at.isoformat(),
            "updated_at": rule.updated_at.isoformat(),
        }

    def list(self, actor: User, allowed_sites: set[UUID]) -> list[Rule]:
        statement = select(Rule).where(
            Rule.org_id == actor.org_id,
            or_(Rule.site_id.is_(None), Rule.site_id.in_(allowed_sites)) if allowed_sites else Rule.site_id.is_(None),
        ).order_by(Rule.name)
        return list(self.session.scalars(statement))

    def get(self, actor: User, rule_id: UUID, allowed_sites: set[UUID]) -> Rule:
        rule = self.session.scalar(select(Rule).where(Rule.id == rule_id, Rule.org_id == actor.org_id))
        if rule is None or (rule.site_id is not None and rule.site_id not in allowed_sites):
            raise ApiError("not_found", "Rule not found.", 404)
        return rule

    def create(self, actor: User, allowed_sites: set[UUID], data: dict, ip: str | None) -> tuple[Rule, bool]:
        site_id = data.pop("site_id")
        if site_id is None and actor.role != "admin":
            raise ApiError("forbidden", "Only an admin can create an organisation-wide rule.", 403)
        if site_id is not None:
            if site_id not in allowed_sites:
                raise ApiError("forbidden", "You do not have permission to configure this site.", 403)
            site = self.session.get(Site, site_id)
            if site is None or site.org_id != actor.org_id:
                raise ApiError("not_found", "Site not found.", 404)
        data["zone_json"] = data.pop("zone")
        if "time_window" in data:
            data["time_window_json"] = data.pop("time_window")
        rule = Rule(org_id=actor.org_id, site_id=site_id, **data)
        scope_match = Rule.site_id.is_(None) if site_id is None else or_(Rule.site_id.is_(None), Rule.site_id == site_id)
        overlap = self.session.scalar(select(Rule.id).where(
            Rule.org_id == actor.org_id, Rule.event_type == rule.event_type,
            Rule.enabled.is_(True), scope_match,
        ).limit(1)) is not None
        self.session.add(rule)
        self.session.flush()
        self.session.add(RuleVersion(
            rule_id=rule.id,
            version=rule.version,
            snapshot_json=self.snapshot(rule),
        ))
        self.audit.record(action="rule.created", object_type="rule", object_id=str(rule.id),
                          user_id=actor.id, org_id=actor.org_id, ip=ip,
                          details={
                              "name": rule.name,
                              "site_id": str(site_id) if site_id else None,
                              "version": rule.version,
                          })
        self._commit()
        return rule, overlap

    def update(self, actor: User, rule: Rule, changes: dict, ip: str | None) -> Rule:
        field_names = {"zone": "zone_json", "time_window": "time_window_json"}
        material_changes = {
            key: value
            for key, value in changes.items()
            if getattr(rule, field_names.get(key, key)) != value
        }
        if not material_changes:
            return rule

        before = {
            key: getattr(rule, field_names.get(key, key))
            for key in material_changes
        }
        for key, value in material_changes.items():
            setattr(rule, field_names.get(key, key), value)
        rule.version += 1
        rule.updated_at = datetime.now(timezone.utc)
        self.session.add(RuleVersion(
            rule_id=rule.id,
            version=rule.version,
            snapshot_json=self.snapshot(rule),
        ))
        self.audit.record(action="rule.updated", object_type="rule", object_id=str(rule.id),
                          user_id=actor.id, org_id=actor.org_id, ip=ip,
                          details={
                              "changed_fields": sorted(material_changes),
                              "before": before,
                              "after": material_changes,
                              "version": rule.version,
                          })
        self._commit()
        return rule

    def _commit(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
