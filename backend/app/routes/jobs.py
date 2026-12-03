"""HTTP status and retry endpoints for recorded-video jobs."""

from uuid import UUID

from flask import Blueprint, g, jsonify, request

from ..extensions import db
from ..repositories.auth import SiteRepository, UserRepository
from ..services.authorization import AuthorizationService
from ..services.jobs import JobService
from .auth import require_role

jobs_blueprint = Blueprint("jobs", __name__)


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
