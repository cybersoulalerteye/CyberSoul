"""Site-scoped incident and evidence reads; empty scope always returns no rows."""

from uuid import UUID
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, load_only

from ..models import (
    Detection,
    Evidence,
    Incident,
    IncidentAction,
    ProcessingJob,
    Site,
    VideoAsset,
)


class IncidentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def search(
        self,
        site_ids: set[UUID],
        *,
        status: str | None = None,
        label: str | None = None,
        priority: str | None = None,
        site_id: UUID | None = None,
        query: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        cursor: tuple[datetime, UUID] | None = None,
        limit: int | None = 200,
    ) -> list[Incident]:
        if not site_ids:
            return []
        statement = (
            select(Incident)
            .join(Site, Incident.site_id == Site.id)
            .where(
                Incident.site_id.in_(site_ids),
                Incident.org_id == Site.org_id,
            )
        )
        if status:
            statement = statement.where(Incident.status == status)
        if label:
            statement = statement.where(Incident.review_label == label)
        if priority:
            statement = statement.where(Incident.priority == priority)
        if site_id:
            statement = statement.where(Incident.site_id == site_id)
        if query:
            term = f"%{query.strip()}%"
            statement = statement.where(or_(Incident.short_code.ilike(term), Incident.type.ilike(term)))
        if created_from:
            statement = statement.where(Incident.created_at >= created_from)
        if created_to:
            statement = statement.where(Incident.created_at < created_to)
        if cursor is not None:
            cursor_created_at, cursor_id = cursor
            statement = statement.where(or_(
                Incident.created_at < cursor_created_at,
                and_(
                    Incident.created_at == cursor_created_at,
                    Incident.id < cursor_id,
                ),
            ))
        statement = statement.options(load_only(
            Incident.id,
            Incident.short_code,
            Incident.site_id,
            Incident.source_id,
            Incident.video_asset_id,
            Incident.rule_id,
            Incident.rule_version,
            Incident.priority_factors_json,
            Incident.type,
            Incident.priority,
            Incident.priority_reason,
            Incident.status,
            Incident.review_label,
            Incident.owner_user_id,
            Incident.related_incident_ids_json,
            Incident.created_at,
            Incident.updated_at,
            Incident.closed_at,
        )).order_by(Incident.created_at.desc(), Incident.id.desc())
        if limit is not None:
            statement = statement.limit(limit)
        return list(self.session.scalars(statement))

    def get_for_sites(self, incident_id: str, site_ids: set[UUID]) -> Incident | None:
        if not site_ids:
            return None
        return self.session.scalar(
            select(Incident)
            .join(Site, Incident.site_id == Site.id)
            .where(
                Incident.short_code == incident_id,
                Incident.site_id.in_(site_ids),
                Incident.org_id == Site.org_id,
            )
        )

    def get_by_dedupe_group_key_for_sites(
        self, dedupe_group_key: str, site_ids: set[UUID]
    ) -> Incident | None:
        if not site_ids:
            return None
        return self.session.scalar(
            select(Incident)
            .join(Site, Incident.site_id == Site.id)
            .where(
                Incident.dedupe_group_key == dedupe_group_key,
                Incident.site_id.in_(site_ids),
                Incident.org_id == Site.org_id,
            )
        )


class DetectionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_group_for_sites(self, detection_ids: list[UUID], site_ids: set[UUID]) -> list[Detection]:
        if not detection_ids or not site_ids:
            return []
        return list(self.session.scalars(
            select(Detection).join(VideoAsset, Detection.video_asset_id == VideoAsset.id)
            .where(Detection.id.in_(detection_ids), VideoAsset.site_id.in_(site_ids))
        ))


class VideoAssetRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_for_sites(self, asset_id: UUID, site_ids: set[UUID]) -> VideoAsset | None:
        if not site_ids:
            return None
        return self.session.scalar(select(VideoAsset).where(
            VideoAsset.id == asset_id, VideoAsset.site_id.in_(site_ids),
            VideoAsset.deleted_at.is_(None)))

    def get_any(self, asset_id: UUID) -> VideoAsset | None:
        return self.session.get(VideoAsset, asset_id)

    def list_for_sites(self, site_ids: set[UUID], *, status: str | None = None,
                       site_id: UUID | None = None, source_id: UUID | None = None,
                       query: str | None = None, limit: int = 200) -> list[VideoAsset]:
        if not site_ids:
            return []
        statement = select(VideoAsset).where(
            VideoAsset.site_id.in_(site_ids), VideoAsset.deleted_at.is_(None)
        )
        if status:
            statement = statement.where(VideoAsset.status == status)
        if site_id:
            statement = statement.where(VideoAsset.site_id == site_id)
        if source_id:
            statement = statement.where(VideoAsset.source_id == source_id)
        if query:
            statement = statement.where(VideoAsset.original_name.ilike(f"%{query.strip()}%"))
        return list(self.session.scalars(
            statement.options(load_only(
                VideoAsset.id,
                VideoAsset.site_id,
                VideoAsset.source_id,
                VideoAsset.original_name,
                VideoAsset.size_bytes,
                VideoAsset.duration_s,
                VideoAsset.captured_at,
                VideoAsset.notes,
                VideoAsset.status,
                VideoAsset.created_at,
            )).order_by(VideoAsset.created_at.desc(), VideoAsset.id.desc()).limit(limit)
        ))


class ProcessingJobRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def for_assets(self, job_ids: set[UUID], asset_ids: set[UUID]) -> list[ProcessingJob]:
        if not job_ids or not asset_ids:
            return []
        return list(self.session.scalars(
            select(ProcessingJob).options(load_only(
                ProcessingJob.id, ProcessingJob.video_asset_id, ProcessingJob.status
            )).where(
                ProcessingJob.id.in_(job_ids),
                ProcessingJob.video_asset_id.in_(asset_ids),
            )
        ))

    def for_video_asset(self, asset_id: UUID, site_ids: set[UUID]) -> list[ProcessingJob]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(ProcessingJob).join(VideoAsset, ProcessingJob.video_asset_id == VideoAsset.id)
            .where(ProcessingJob.video_asset_id == asset_id,
                   VideoAsset.site_id.in_(site_ids), VideoAsset.deleted_at.is_(None))
            .options(load_only(
                ProcessingJob.id,
                ProcessingJob.status,
                ProcessingJob.progress_pct,
                ProcessingJob.attempts,
                ProcessingJob.error_code,
                ProcessingJob.warnings_json,
                ProcessingJob.queued_at,
                ProcessingJob.started_at,
                ProcessingJob.completed_at,
            ))
            .order_by(ProcessingJob.queued_at.desc())
        ))


class IncidentForAssetRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def for_video_asset(self, asset_id: UUID, site_ids: set[UUID]) -> list[Incident]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(Incident)
            .join(Site, Incident.site_id == Site.id)
            .where(
                Incident.video_asset_id == asset_id,
                Incident.site_id.in_(site_ids),
                Incident.org_id == Site.org_id,
            )
            .options(load_only(
                Incident.id,
                Incident.short_code,
                Incident.site_id,
                Incident.source_id,
                Incident.video_asset_id,
                Incident.rule_id,
                Incident.rule_version,
                Incident.priority_factors_json,
                Incident.type,
                Incident.priority,
                Incident.priority_reason,
                Incident.status,
                Incident.review_label,
                Incident.owner_user_id,
                Incident.related_incident_ids_json,
                Incident.created_at,
                Incident.updated_at,
                Incident.closed_at,
            ))
            .order_by(Incident.created_at.desc())
        ))


class EvidenceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_for_sites(self, evidence_id: UUID, site_ids: set[UUID]) -> Evidence | None:
        if not site_ids:
            return None
        return self.session.scalar(
            select(Evidence).join(Incident, Evidence.incident_id == Incident.id)
            .where(Evidence.id == evidence_id, Incident.site_id.in_(site_ids)))

    def for_incident(self, incident_id: UUID, site_ids: set[UUID]) -> list[Evidence]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(Evidence).join(Incident, Evidence.incident_id == Incident.id)
            .where(Evidence.incident_id == incident_id, Incident.site_id.in_(site_ids))
            .options(load_only(
                Evidence.id,
                Evidence.video_asset_id,
                Evidence.clip_start_s,
                Evidence.clip_end_s,
                Evidence.created_at,
            ))
            .order_by(Evidence.created_at)
        ))


class IncidentActionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def for_incident(self, incident_id: UUID, site_ids: set[UUID]) -> list[IncidentAction]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(IncidentAction).join(Incident, IncidentAction.incident_id == Incident.id)
            .where(IncidentAction.incident_id == incident_id, Incident.site_id.in_(site_ids))
            .order_by(IncidentAction.created_at, IncidentAction.id)
        ))
