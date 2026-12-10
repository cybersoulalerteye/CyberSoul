"""Append-only audit search and site-scoped operational reports."""

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import select
from uuid import UUID

from ..errors import ApiError
from ..extensions import db
from ..models import Site
from ..pagination import encode_cursor
from ..repositories.auth import (
    AUDIT_ACTIONS,
    AUDIT_OBJECT_TYPES,
    SiteRepository,
    UserRepository,
)
from ..schemas.reports import AuditFilters, ReportFilters
from ..services.authorization import AuthorizationService
from ..services.incidents import IncidentService
from ..services.reports import ReportService
from .auth import require_role
from .validation import validate_request

reports_blueprint = Blueprint("reports", __name__)


def _service() -> ReportService:
    return ReportService(db.session)


def _allowed_sites() -> set[UUID]:
    return AuthorizationService(UserRepository(db.session), SiteRepository(db.session)).allowed_site_ids(g.current_user)


def _filters(schema):
    try:
        return validate_request(schema, request.args.to_dict())
    except ApiError as error:
        if error.status_code == 400 and error.code == "validation_error":
            raise ApiError(error.code, error.message, 422, error.details) from error
        raise


def _dates(filters):
    if filters.from_ and filters.to and filters.to <= filters.from_:
        raise ApiError("validation_error", "The to date must be later than the from date.", 422)


@reports_blueprint.get("/audit")
@require_role("admin", "manager", "operator", "viewer")
def audit_list():
    filters = _filters(AuditFilters)
    _dates(filters)
    if filters.action and filters.action not in AUDIT_ACTIONS:
        raise ApiError("validation_error", "Unknown audit action.", 422)
    if filters.object_type and filters.object_type not in AUDIT_OBJECT_TYPES:
        raise ApiError("validation_error", "Unknown audit object type.", 422)
    rows = _service().audit_rows(g.current_user, _allowed_sites(), user=filters.user,
        action=filters.action, object_type=filters.object_type, object_id=filters.object_id,
        start=filters.from_, end=filters.to, site=filters.site,
        cursor=filters.cursor, limit=filters.limit + 1)
    has_more = len(rows) > filters.limit
    page = rows[:filters.limit]
    next_cursor = (
        encode_cursor(page[-1].created_at, page[-1].id)
        if has_more and page else None
    )
    return jsonify({
        "entries": [_service().serialize_audit(row) for row in page],
        "next_cursor": next_cursor,
        "page_size": filters.limit,
    })


@reports_blueprint.get("/audit/export.csv")
@require_role("admin", "manager", "operator", "viewer")
def audit_export():
    filters = _filters(AuditFilters)
    _dates(filters)
    if filters.action and filters.action not in AUDIT_ACTIONS:
        raise ApiError("validation_error", "Unknown audit action.", 422)
    if filters.object_type and filters.object_type not in AUDIT_OBJECT_TYPES:
        raise ApiError("validation_error", "Unknown audit object type.", 422)
    service = _service()
    rows = service.audit_rows(g.current_user, _allowed_sites(), user=filters.user,
        action=filters.action, object_type=filters.object_type, object_id=filters.object_id,
        start=filters.from_,
        end=filters.to, site=filters.site)
    output_rows = [[row.created_at.isoformat(), row.user_id, row.action, row.object_type,
                    row.object_id, row.details_json, row.ip] for row in rows]
    body = service.csv_bytes(["time_utc", "user_id", "action", "object_type", "object_id", "details", "ip"], output_rows)
    service.record_export(g.current_user, request.remote_addr, object_type="audit_export",
                          object_id=str(filters.site or "filtered"), count=len(rows))
    return Response(body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="audit.csv"'})


@reports_blueprint.get("/reports/metrics")
@require_role("admin", "manager", "operator", "viewer")
def report_metrics():
    filters = _filters(ReportFilters)
    _dates(filters)
    return jsonify(_service().metrics(g.current_user, _allowed_sites(), filters.site,
                                      filters.from_, filters.to))


@reports_blueprint.get("/reports/quality")
@require_role("admin", "manager", "operator", "viewer")
def report_quality():
    filters = _filters(ReportFilters)
    _dates(filters)
    return jsonify(_service().quality(g.current_user, _allowed_sites(), filters.site,
                                      filters.from_, filters.to))


@reports_blueprint.get("/reports/funnel")
@require_role("admin", "manager", "operator", "viewer")
def report_funnel():
    filters = _filters(ReportFilters)
    _dates(filters)
    return jsonify(_service().funnel(g.current_user, _allowed_sites(), filters.site,
                                     filters.from_, filters.to))


@reports_blueprint.get("/reports/export.csv")
@require_role("admin", "manager", "operator", "viewer")
def report_export():
    filters = _filters(ReportFilters)
    _dates(filters)
    service = _service()
    incidents = service.incidents(g.current_user, _allowed_sites(), filters.site,
                                  filters.from_, filters.to)
    site_names = {site.id: site.name for site in db.session.scalars(
        select(Site).where(Site.id.in_({item.site_id for item in incidents})))} if incidents else {}
    rows = [[item.id, site_names.get(item.site_id, "[deleted]"), item.type, item.priority,
             item.status, item.review_label, item.owner_user_id,
             item.created_at.isoformat(), item.updated_at.isoformat()] for item in incidents]
    body = service.csv_bytes(["id", "site", "type", "priority", "status", "review_label",
                              "owner_user_id", "created_at_utc", "updated_at_utc"], rows)
    IncidentService(db.session).record_export(
        g.current_user, incidents, object_type="incident_export",
        object_id=str(filters.site or "filtered"), ip=request.remote_addr,
        count=len(incidents),
    )
    return Response(body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="incidents.csv"'})
