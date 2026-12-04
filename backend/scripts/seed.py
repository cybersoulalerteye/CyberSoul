"""Load idempotent, clearly labeled sample data for local demonstrations."""

from app import create_app
from app.extensions import db
from app.models import Incident, Organisation, Site, VideoSource

SAMPLE_ORGANISATION = "AlertEye Sample Organisation"
SAMPLE_INCIDENT_ID = "DEMO01"


def seed() -> bool:
    app = create_app()
    with app.app_context():
        existing = db.session.query(Organisation.id).filter_by(name=SAMPLE_ORGANISATION).first()
        if existing:
            print("Sample data already exists; no rows added.")
            return False

        organisation = Organisation(name=SAMPLE_ORGANISATION)
        db.session.add(organisation)
        db.session.flush()

        site = Site(
            org_id=organisation.id,
            name="Sample Site",
            region="Sample Region",
            timezone="UTC",
        )
        db.session.add(site)
        db.session.flush()

        source = VideoSource(
            site_id=site.id,
            label="Sample recorded source",
            type="file",
            make_model="Sample file source",
            protocol="upload",
            status="planned",
            notes="Sample record only; no live camera integration is configured.",
        )
        db.session.add(source)
        db.session.flush()

        incident = Incident(
            short_code=SAMPLE_INCIDENT_ID,
            org_id=organisation.id,
            site_id=site.id,
            source_id=source.id,
            type="restricted_zone_intrusion",
            priority="medium",
            priority_reason="Sample incident for local demonstration data.",
            status="new",
        )
        db.session.add(incident)
        db.session.commit()

        print(
            "Loaded SAMPLE data: sample organisation, site, planned file source, "
            f"and incident {incident.short_code}."
        )
        return True


if __name__ == "__main__":
    seed()
