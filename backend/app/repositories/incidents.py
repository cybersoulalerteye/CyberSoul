"""Site-scoped incident and evidence reads; empty scope always returns no rows."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Evidence, Incident


class IncidentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_for_sites(self, site_ids: set[UUID]) -> list[Incident]:
        if not site_ids:
            return []
        return list(self.session.scalars(select(Incident).where(Incident.site_id.in_(site_ids))))

    def get_for_sites(self, incident_id: str, site_ids: set[UUID]) -> Incident | None:
        if not site_ids:
            return None
        return self.session.scalar(select(Incident).where(
            Incident.id == incident_id, Incident.site_id.in_(site_ids)))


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
