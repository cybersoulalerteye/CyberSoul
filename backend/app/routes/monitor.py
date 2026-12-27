"""Authenticated monitoring dashboard read endpoints."""

from flask import Blueprint, g, jsonify
from uuid import UUID

from ..extensions import db
from ..repositories.auth import SiteRepository, UserRepository
from ..services.authorization import AuthorizationService
from ..services.monitor import MonitorOverviewService
from .auth import require_role

monitor_blueprint = Blueprint("monitor", __name__)


@monitor_blueprint.get("/overview")
@require_role("admin", "manager", "operator", "viewer")
def overview():
    actor = g.current_user
    allowed_sites: set[UUID] = AuthorizationService(
        UserRepository(db.session), SiteRepository(db.session)
    ).allowed_site_ids(actor)
    return jsonify(MonitorOverviewService(db.session).get_overview(actor, allowed_sites))
