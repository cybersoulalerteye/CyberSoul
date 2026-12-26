"""Site-scoped configuration reads for recorded video sources."""

from uuid import UUID

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..errors import ApiError
from ..extensions import db
from ..models import Site, VideoSource
from ..repositories.auth import SiteRepository, UserRepository
from ..services.authorization import AuthorizationService
from .auth import require_role

sources_blueprint = Blueprint("sources", __name__)


@sources_blueprint.get("")
@require_role("admin", "manager", "operator", "viewer")
def list_sources():
    actor = g.current_user
    allowed_sites = AuthorizationService(
        UserRepository(db.session), SiteRepository(db.session)
    ).allowed_site_ids(actor)
    site_value = request.args.get("site_id")
    site_id = None
    if site_value:
        try:
            site_id = UUID(site_value)
        except ValueError as exc:
            raise ApiError("validation_error", "site_id must be a UUID.", 422) from exc
        if site_id not in allowed_sites:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
    if not allowed_sites:
        return jsonify({"sources": []})
    statement = (
        select(VideoSource)
        .join(Site, VideoSource.site_id == Site.id)
        .where(
            VideoSource.site_id.in_(allowed_sites),
            Site.org_id == actor.org_id,
        )
        .order_by(VideoSource.label, VideoSource.id)
    )
    if site_id is not None:
        statement = statement.where(VideoSource.site_id == site_id)
    return jsonify({
        "sources": [
            {
                "id": str(source.id),
                "site_id": str(source.site_id),
                "label": source.label,
                "type": source.type,
                "make_model": source.make_model,
                "protocol": source.protocol,
                "status": source.status,
                "notes": source.notes,
            }
            for source in db.session.scalars(statement)
        ],
    })
