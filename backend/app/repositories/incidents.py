"""Site-scoped incident and evidence reads; empty scope always returns no rows."""

from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import Detection, Evidence, Incident, IncidentAction, ProcessingJob, VideoAsset


class IncidentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_for_sites(self, site_ids: set[UUID]) -> list[Incident]:
        if not site_ids:
            return []
        return list(self.session.scalars(select(Incident).where(Incident.site_id.in_(site_ids))))

    def search(
        self,
        site_ids: set[UUID],
        *,
        status: str | None = None,
        label: str | None = None,
        priority: str | None = None,
        site_id: UUID | None = None,
        query: str | None = None,
        limit: int | None = 200,
    ) -> list[Incident]:
        if not site_ids:
            return []
        statement = select(Incident).where(Incident.site_id.in_(site_ids))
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
            statement = statement.where(or_(Incident.id.ilike(term), Incident.type.ilike(term)))
        statement = statement.order_by(Incident.created_at.desc())
        if limit is not None:
            statement = statement.limit(limit)
        return list(self.session.scalars(statement))

    def get_for_sites(self, incident_id: str, site_ids: set[UUID]) -> Incident | None:
        if not site_ids:
            return None
        return self.session.scalar(select(Incident).where(
            Incident.id == incident_id, Incident.site_id.in_(site_ids)))

    def get_by_dedupe_key_for_sites(self, dedupe_key: str, site_ids: set[UUID]) -> Incident | None:
        if not site_ids:
            return None
        return self.session.scalar(select(Incident).where(
            Incident.dedupe_key == dedupe_key, Incident.site_id.in_(site_ids)))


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
            VideoAsset.id == asset_id, VideoAsset.site_id.in_(site_ids)))


class ProcessingJobRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def for_assets(self, job_ids: set[UUID], asset_ids: set[UUID]) -> list[ProcessingJob]:
        if not job_ids or not asset_ids:
            return []
        return list(self.session.scalars(select(ProcessingJob).where(
            ProcessingJob.id.in_(job_ids), ProcessingJob.video_asset_id.in_(asset_ids))))


class EvidenceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_for_sites(self, site_ids: set[UUID]) -> list[Evidence]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(Evidence).join(Incident, Evidence.incident_id == Incident.id)
            .where(Incident.site_id.in_(site_ids))))

    def get_for_sites(self, evidence_id: UUID, site_ids: set[UUID]) -> Evidence | None:
        if not site_ids:
            return None
        return self.session.scalar(
            select(Evidence).join(Incident, Evidence.incident_id == Incident.id)
            .where(Evidence.id == evidence_id, Incident.site_id.in_(site_ids)))

    def for_incident(self, incident_id: str, site_ids: set[UUID]) -> list[Evidence]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(Evidence).join(Incident, Evidence.incident_id == Incident.id)
            .where(Evidence.incident_id == incident_id, Incident.site_id.in_(site_ids))
            .order_by(Evidence.created_at)
        ))


class IncidentActionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def for_incident(self, incident_id: str, site_ids: set[UUID]) -> list[IncidentAction]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(IncidentAction).join(Incident, IncidentAction.incident_id == Incident.id)
            .where(IncidentAction.incident_id == incident_id, Incident.site_id.in_(site_ids))
            .order_by(IncidentAction.created_at, IncidentAction.id)
        ))
