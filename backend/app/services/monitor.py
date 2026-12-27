"""Database-backed operational summary for the monitoring dashboard."""

from collections import Counter
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..models import AuditLog, Incident, ProcessingJob, Site, User, VideoAsset, VideoSource


ACTIVE_STATUSES = ("new", "assigned", "acknowledged", "investigating", "escalated")
AUDIT_LABELS = {
    "view": "viewed",
    "export": "exported",
    "status_change": "changed status",
    "assign": "assigned",
    "resolve": "resolved",
    "delete_request": "requested deletion",
    "footage_view": "viewed evidence",
    "footage_export": "exported evidence",
    "retention_change": "changed retention",
    "permission_change": "changed permissions",
    "handover_ack": "acknowledged handover",
}


class MonitorOverviewService:
    """Read current incident, job, source, and audit data within site scope."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_overview(self, actor: User, allowed_site_ids: set[UUID]) -> dict:
        if not allowed_site_ids:
            return self._empty_overview()

        scope = (
            Incident.site_id.in_(allowed_site_ids),
            Site.org_id == actor.org_id,
            Incident.priority_reason.not_ilike("sample %"),
        )
        active_count = self.session.scalar(
            select(func.count()).select_from(Incident).join(Site, Incident.site_id == Site.id)
            .where(*scope, Incident.status.in_(ACTIVE_STATUSES))
        ) or 0
        awaiting_count = self.session.scalar(
            select(func.count()).select_from(Incident).join(Site, Incident.site_id == Site.id)
            .where(*scope, Incident.review_label.is_(None), Incident.status != "closed")
        ) or 0
        escalated_count = self.session.scalar(
            select(func.count()).select_from(Incident).join(Site, Incident.site_id == Site.id)
            .where(*scope, Incident.status == "escalated")
        ) or 0

        priority_order = case(
            (Incident.priority == "high", 3),
            (Incident.priority == "medium", 2),
            else_=1,
        )
        queue_rows = self.session.execute(
            select(Incident, Site.name, VideoSource.label)
            .join(Site, Incident.site_id == Site.id)
            .outerjoin(VideoSource, Incident.source_id == VideoSource.id)
            .where(*scope, Incident.status.in_(ACTIVE_STATUSES))
            .order_by(priority_order.desc(), Incident.created_at.asc())
            .limit(10)
        ).all()

        job_counts = Counter(dict(self.session.execute(
            select(ProcessingJob.status, func.count())
            .join(VideoAsset, ProcessingJob.video_asset_id == VideoAsset.id)
            .join(Site, VideoAsset.site_id == Site.id)
            .where(VideoAsset.site_id.in_(allowed_site_ids), Site.org_id == actor.org_id)
            .group_by(ProcessingJob.status)
        ).all()))

        source_rows = self.session.execute(
            select(VideoSource, Site.name)
            .join(Site, VideoSource.site_id == Site.id)
            .where(
                VideoSource.site_id.in_(allowed_site_ids), Site.org_id == actor.org_id,
                or_(VideoSource.notes.is_(None), ~VideoSource.notes.ilike("sample%")),
            )
            .order_by(Site.name, VideoSource.label)
        ).all()

        incident_ids = set(self.session.scalars(
            select(Incident.short_code).join(Site, Incident.site_id == Site.id)
            .where(*scope)
        ))
        source_ids = {
            str(source_id) for source_id in self.session.scalars(
                select(VideoSource.id).join(Site, VideoSource.site_id == Site.id)
                .where(
                    VideoSource.site_id.in_(allowed_site_ids), Site.org_id == actor.org_id,
                    or_(VideoSource.notes.is_(None), ~VideoSource.notes.ilike("sample%")),
                )
            )
        }
        evidence_ids = {
            str(asset_id) for asset_id in self.session.scalars(
                select(VideoAsset.id).join(Site, VideoAsset.site_id == Site.id)
                .where(VideoAsset.site_id.in_(allowed_site_ids), Site.org_id == actor.org_id)
            )
        }
        visible_object_ids = incident_ids | source_ids | evidence_ids | {str(value) for value in allowed_site_ids}
        activity_query = (
            select(AuditLog, User.email)
            .outerjoin(User, AuditLog.user_id == User.id)
            .where(
                AuditLog.org_id == actor.org_id,
                AuditLog.object_type.in_(("incident", "source", "evidence", "site")),
            )
        )
        if actor.role not in {"admin", "manager"}:
            activity_query = activity_query.where(AuditLog.object_id.in_(visible_object_ids))
        activity_rows = self.session.execute(
            activity_query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(15)
        ).all()

        red = self.session.scalar(
            select(Incident.id).join(Site, Incident.site_id == Site.id)
            .where(*scope, Incident.status == "escalated", Incident.priority == "high")
            .limit(1)
        ) is not None
        rag_status = "red" if red else "amber" if active_count or awaiting_count else "green"
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "counts": {
                "active_incidents": active_count,
                "awaiting_verification": awaiting_count,
                "escalated": escalated_count,
                "jobs_processing": job_counts["processing"],
                "jobs_queued": job_counts["queued"],
                "jobs_failed": job_counts["failed"],
            },
            "rag_status": rag_status,
            "incident_queue": [
                {
                    "id": incident.short_code,
                    "created_at": incident.created_at.isoformat(),
                    "site_name": site_name,
                    "source_name": source_name or "—",
                    "type": incident.type,
                    "priority": incident.priority,
                    "status": incident.status,
                    "review_label": incident.review_label,
                }
                for incident, site_name, source_name in queue_rows
            ],
            "sources": [
                {
                    "id": str(source.id),
                    "label": source.label,
                    "site_name": site_name,
                    "integration_status": source.status,
                }
                for source, site_name in source_rows
            ],
            "activity": [
                {
                    "id": str(log.id),
                    "timestamp": log.created_at.isoformat(),
                    "actor": email or "System",
                    "action": AUDIT_LABELS.get(log.action, log.action.replace("_", " ")),
                    "object_label": f"{log.object_type} {log.object_id}" if log.object_id else log.object_type,
                }
                for log, email in activity_rows
            ],
            "runtime_telemetry": {
                "available": False,
                "message": "Worker heartbeat, last frame, and inference FPS are not recorded by the current backend.",
            },
        }

    @staticmethod
    def _empty_overview() -> dict:
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "counts": {
                "active_incidents": 0,
                "awaiting_verification": 0,
                "escalated": 0,
                "jobs_processing": 0,
                "jobs_queued": 0,
                "jobs_failed": 0,
            },
            "rag_status": "green",
            "incident_queue": [],
            "sources": [],
            "activity": [],
            "runtime_telemetry": {
                "available": False,
                "message": "Worker heartbeat, last frame, and inference FPS are not recorded by the current backend.",
            },
        }
