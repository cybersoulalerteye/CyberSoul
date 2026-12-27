"""HTTP status and retry endpoints for recorded-video jobs."""

from uuid import UUID

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..extensions import db
from ..repositories.auth import SiteRepository, UserRepository
from ..services.authorization import AuthorizationService
from ..services.jobs import JobService
from ..models import ProcessingJob, Site, VideoAsset, VideoSource
from .auth import require_role

jobs_blueprint = Blueprint("jobs", __name__)


@jobs_blueprint.get("")
@require_role("admin", "manager", "operator", "viewer")
def list_jobs():
    """List real processing jobs within the caller's site scope."""
    allowed = _scope()
    if not allowed:
        return jsonify({"jobs": []})
    query = (
        select(ProcessingJob, VideoAsset, Site.name, VideoSource.label)
        .join(VideoAsset, ProcessingJob.video_asset_id == VideoAsset.id)
        .join(Site, VideoAsset.site_id == Site.id)
        .outerjoin(VideoSource, VideoAsset.source_id == VideoSource.id)
        .where(VideoAsset.site_id.in_(allowed), VideoAsset.deleted_at.is_(None))
        .order_by(ProcessingJob.queued_at.desc())
    )
    status = request.args.get("status")
    if status in {"queued", "processing", "completed", "failed"}:
        query = query.where(ProcessingJob.status == status)
    rows = db.session.execute(query.limit(200)).all()
    jobs = []
    for job, asset, site_name, source_label in rows:
        item = JobService.serialize(job)
        item.update({"evidence_name": asset.original_name or "Recorded video", "site_name": site_name,
                     "source_name": source_label or "Uploaded file", "size_bytes": asset.size_bytes,
                     "duration_s": float(asset.duration_s) if asset.duration_s is not None else None})
        jobs.append(item)
    return jsonify({"jobs": jobs})


def _scope() -> set[UUID]:
    return AuthorizationService(UserRepository(db.session), SiteRepository(db.session)).allowed_site_ids(g.current_user)


@jobs_blueprint.get("/<uuid:job_id>")
@require_role("admin", "manager", "operator", "viewer")
def get_job(job_id: UUID):
    service = JobService(db.session)
    return jsonify({"job": service.serialize(service.get(g.current_user, _scope(), job_id))})


@jobs_blueprint.post("/<uuid:job_id>/retry")
@require_role("admin", "manager", "operator")
def retry_job(job_id: UUID):
    service = JobService(db.session)
    job = service.retry(g.current_user, _scope(), job_id, request.remote_addr)
    return jsonify({"job": service.serialize(job)})
