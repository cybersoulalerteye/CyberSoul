"""Site-scoped audit reads, operational metrics, and CSV export data."""

import csv
from datetime import datetime, timezone
from io import StringIO
from statistics import median
from uuid import UUID

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.orm import Session, load_only

from ..errors import ApiError
from ..models import (
    AuditLog,
    Evidence,
    Incident,
    IncidentAction,
    ProcessingJob,
    Rule,
    Site,
    User,
    VideoAsset,
    VideoSource,
)
from ..pagination import decode_audit_cursor
from ..repositories.auth import AuditRepository


def parse_time(value: datetime | None) -> datetime | None:
    return value.astimezone(timezone.utc) if value else None


class ReportService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def sites_for(self, actor: User, allowed: set[UUID], requested: UUID | None) -> set[UUID]:
        if requested is not None and requested not in allowed:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
        return {requested} if requested else allowed

    def incidents(self, actor: User, allowed: set[UUID], site: UUID | None,
                  start: datetime | None, end: datetime | None) -> list[Incident]:
        sites = self.sites_for(actor, allowed, site)
        if not sites:
            return []
        query = (
            select(Incident)
            .join(Site, Incident.site_id == Site.id)
            .where(
                Incident.site_id.in_(sites),
                Incident.org_id == Site.org_id,
            )
        )
        if start:
            query = query.where(Incident.created_at >= parse_time(start))
        if end:
            query = query.where(Incident.created_at < parse_time(end))
        return list(self.session.scalars(query.order_by(Incident.created_at.desc())))

    def audit_rows(self, actor: User, allowed: set[UUID], *, user: UUID | None = None,
                   action: str | None = None, object_type: str | None = None,
                   object_id: str | None = None,
                   start: datetime | None = None, end: datetime | None = None,
                   site: UUID | None = None, cursor: str | None = None,
                   limit: int | None = 100) -> list[AuditLog]:
        sites = self.sites_for(actor, allowed, site)
        query = select(AuditLog).where(AuditLog.org_id == actor.org_id)
        if user:
            query = query.where(AuditLog.user_id == user)
        if action:
            query = query.where(AuditLog.action == action)
        if object_type:
            query = query.where(AuditLog.object_type == object_type)
        if object_id is not None:
            query = query.where(AuditLog.object_id == object_id)
        if start:
            query = query.where(AuditLog.created_at >= parse_time(start))
        if end:
            query = query.where(AuditLog.created_at < parse_time(end))
        # Managers/admins can see org-wide events. Site-scoped roles only see
        # records whose referenced operational object belongs to an allowed site.
        if not (actor.role in {"admin", "manager"} and site is None):
            audit_object_id = func.replace(
                func.lower(AuditLog.object_id), "-", ""
            )

            def uuid_ids(model, *criteria):
                normalized_id = func.replace(
                    func.lower(cast(model.id, String)), "-", ""
                )
                statement = select(normalized_id)
                if criteria:
                    statement = statement.where(*criteria)
                return statement

            scope_filters = [
                and_(
                    AuditLog.object_type == "incident",
                    AuditLog.object_id.in_(
                        select(Incident.short_code)
                        .join(Site, Incident.site_id == Site.id)
                        .where(
                            Incident.site_id.in_(sites),
                            Incident.org_id == Site.org_id,
                        )
                    ),
                ),
                and_(
                    AuditLog.object_type == "evidence",
                    audit_object_id.in_(
                        uuid_ids(VideoAsset, VideoAsset.site_id.in_(sites))
                    ),
                ),
                and_(
                    AuditLog.object_type == "evidence",
                    audit_object_id.in_(
                        uuid_ids(
                            ProcessingJob,
                            ProcessingJob.video_asset_id == VideoAsset.id,
                            VideoAsset.site_id.in_(sites),
                        ).select_from(ProcessingJob).join(VideoAsset)
                    ),
                ),
                and_(
                    AuditLog.object_type == "evidence",
                    audit_object_id.in_(
                        uuid_ids(
                            Evidence,
                            Evidence.incident_id == Incident.id,
                            Incident.site_id.in_(sites),
                            Incident.org_id == Site.org_id,
                        ).select_from(Evidence)
                        .join(Incident)
                        .join(Site, Incident.site_id == Site.id)
                    ),
                ),
                and_(
                    AuditLog.object_type == "rule",
                    audit_object_id.in_(
                        uuid_ids(
                            Rule,
                            Rule.site_id.in_(sites),
                            Rule.org_id == Site.org_id,
                        ).select_from(Rule).join(Site, Rule.site_id == Site.id)
                    ),
                ),
                and_(
                    AuditLog.object_type == "site",
                    audit_object_id.in_(uuid_ids(Site, Site.id.in_(sites))),
                ),
                and_(
                    AuditLog.object_type == "source",
                    audit_object_id.in_(
                        uuid_ids(VideoSource, VideoSource.site_id.in_(sites))
                    ),
                ),
            ]
            query = query.where(or_(
                AuditLog.user_id == actor.id,
                *scope_filters,
            ))
        if cursor is not None:
            try:
                cursor_created_at, cursor_id = decode_audit_cursor(cursor)
            except ValueError as exc:
                raise ApiError(
                    "validation_error", "The audit cursor is invalid.", 422
                ) from exc
            query = query.where(or_(
                AuditLog.created_at < cursor_created_at,
                and_(
                    AuditLog.created_at == cursor_created_at,
                    AuditLog.id < cursor_id,
                ),
            ))
        query = query.options(load_only(
            AuditLog.id,
            AuditLog.org_id,
            AuditLog.user_id,
            AuditLog.action,
            AuditLog.object_type,
            AuditLog.object_id,
            AuditLog.details_json,
            AuditLog.ip,
            AuditLog.created_at,
        )).order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        if limit is not None:
            query = query.limit(limit)
        return list(self.session.scalars(query))

    @staticmethod
    def serialize_audit(row: AuditLog) -> dict:
        return {"id": str(row.id), "org_id": str(row.org_id),
                "user_id": str(row.user_id) if row.user_id else None, "action": row.action,
                "object_type": row.object_type, "object_id": row.object_id,
                "details": row.details_json, "ip": row.ip,
                "created_at": row.created_at.isoformat()}

    def metrics(self, actor: User, allowed: set[UUID], site: UUID | None,
                start: datetime | None, end: datetime | None) -> dict:
        incidents = self.incidents(actor, allowed, site, start, end)
        site_count = len(self.sites_for(actor, allowed, site))
        start_time = parse_time(start)
        end_time = parse_time(end)
        duration_weeks = (
            max((end_time - start_time).total_seconds() / 604800, 1 / 7)
            if start_time is not None and end_time is not None and end_time > start_time
            else None
        )
        incident_ids = [item.id for item in incidents]
        actions = list(self.session.scalars(select(IncidentAction).where(
            IncidentAction.incident_id.in_(incident_ids)))) if incident_ids else []
        by_incident: dict[str, list[IncidentAction]] = {}
        for action in actions:
            by_incident.setdefault(action.incident_id, []).append(action)
        labeled_times = []
        closed_times = []
        owned_with_action = 0
        for incident in incidents:
            actions_for = by_incident.get(incident.id, [])
            labels = [item.created_at for item in actions_for if item.action_type == "labeled"]
            if labels:
                labeled_times.append((min(labels) - incident.created_at).total_seconds())
            if incident.closed_at:
                closed_times.append((incident.closed_at - incident.created_at).total_seconds())
            if incident.owner_user_id and any(item.action_type not in {"created", "status_changed"} for item in actions_for):
                owned_with_action += 1
        def metric(value, definition, enough=True):
            return {"value": value if enough else None, "definition": definition,
                    "insufficient_data": not enough}

        return {
            "problem_frequency": metric(len(incidents) / (site_count * duration_weeks) if duration_weeks and site_count else None,
                "Incidents per selected site per week in the requested UTC period.", bool(duration_weeks and site_count and incidents)),
            "alert_burden": {
                "total": metric(len(incidents), "Incidents created in the selected period.", bool(incidents)),
                "duplicates": metric(sum(item.review_label == "duplicate" for item in incidents),
                    "Incidents labeled Duplicate by an operator.", bool(incidents)),
                "dismissed": metric(sum(item.review_label == "false_positive" for item in incidents),
                    "Incidents labeled False positive by an operator.", bool(incidents)),
            },
            "verification_time_median_s": metric(median(labeled_times) if labeled_times else None,
                "Median seconds from incident created_at to its first labeled incident action.", bool(labeled_times)),
            "response_ownership_pct": metric(100 * owned_with_action / len(incidents) if incidents else None,
                "Percent of incidents with an assigned owner and at least one documented incident action.", bool(incidents)),
            "closure_time_median_s": metric(median(closed_times) if closed_times else None,
                "Median seconds from incident created_at to closed_at among incidents created in the selected period.", bool(closed_times)),
            "evidence_retrieval_median_s": metric(None,
                "Median duration from an evidence retrieval request to completion; retrieval duration is not recorded by the current data model.", False),
        }

    def quality(self, actor: User, allowed: set[UUID], site: UUID | None,
                start: datetime | None, end: datetime | None) -> dict:
        current = self.incidents(actor, allowed, site, start, end)
        start_time = parse_time(start)
        end_time = parse_time(end)
        duration = (
            end_time - start_time
            if start_time is not None and end_time is not None and end_time > start_time
            else None
        )
        previous: list[Incident] = []
        if duration is not None and start_time is not None:
            previous_start = start_time - duration
            previous = self.incidents(actor, allowed, site, previous_start, start_time)
        labels = ("genuine", "false_positive", "duplicate", "uncertain")
        counts = {label: sum(item.review_label == label for item in current) for label in labels}
        prior = {label: sum(item.review_label == label for item in previous) for label in labels}
        total = sum(counts.values())
        old_total = sum(prior.values())
        return {"labels": {label: {"count": counts[label] if total else None, "percentage": 100 * counts[label] / total if total else None,
                                    "previous_count": prior[label] if old_total else None,
                                    "trend": counts[label] - prior[label] if old_total else None,
                                    "definition": f"Operator-reviewed incidents labeled {label} in the period.",
                                    "insufficient_data": total == 0} for label in labels},
                "reviewed_total": total if total else None, "insufficient_data": total == 0,
                "note": "These are review labels, not model accuracy."}

    def funnel(self, actor: User, allowed: set[UUID], site: UUID | None,
               start: datetime | None, end: datetime | None) -> dict:
        incidents = self.incidents(actor, allowed, site, start, end)
        statuses = ("new", "assigned", "acknowledged", "investigating", "escalated", "resolved", "closed")
        actions = list(self.session.scalars(select(IncidentAction).where(
            IncidentAction.incident_id.in_([item.id for item in incidents])))) if incidents else []
        transitions: dict[tuple[str, str], list[datetime]] = {}
        for action in actions:
            target = action.to_value
            if target is None and isinstance(action.payload_json, dict):
                target = action.payload_json.get("to")
            if action.action_type == "assigned" and target is None:
                target = "assigned"
            if target:
                transitions.setdefault((action.incident_id, target), []).append(action.created_at)
        stages = {}
        for status in statuses:
            durations = []
            count = 0
            for incident in incidents:
                if incident.status == status:
                    count += 1
                stage_times = transitions.get((incident.id, status), [])
                if stage_times:
                    durations.append((min(stage_times) - incident.created_at).total_seconds())
                elif status == "new":
                    durations.append(0)
            stages[status] = {"count": count if incidents else None, "median_time_s": median(durations) if durations else None,
                              "definition": f"Count currently in {status}; median seconds from creation to first entry into this stage.",
                              "insufficient_data": not bool(durations)}
        return {"stages": stages, "insufficient_data": not bool(incidents)}

    def record_export(self, actor: User, ip: str | None, *, object_type: str,
                      object_id: str, count: int) -> None:
        self.audit.record(action="export", object_type=object_type, object_id=object_id,
                          user_id=actor.id, org_id=actor.org_id, ip=ip,
                          details={"format": "csv", "count": count})
        self.session.commit()

    @staticmethod
    def csv_bytes(headers: list[str], rows: list[list[object]]) -> str:
        output = StringIO(newline="")
        writer = csv.writer(output, lineterminator="\r\n")
        writer.writerow(headers)
        for row in rows:
            writer.writerow([ReportService.csv_cell(value) for value in row])
        return output.getvalue()

    @staticmethod
    def csv_cell(value: object) -> str:
        text = "" if value is None else str(value)
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
