"""HTTP routes for the site-scoped incident lifecycle."""

import csv
from io import StringIO
from uuid import UUID

from flask import Blueprint, Response, current_app, g, jsonify, request

from ..errors import ApiError
from ..extensions import db
from ..models import Site
from ..pagination import encode_cursor
from ..repositories.auth import SiteRepository, UserRepository
from ..schemas.incidents import (
    AssignRequest,
    CreateIncidentRequest,
    EscalateRequest,
    IncidentSearch,
    LabelRequest,
    NoteRequest,
    StatusRequest,
)
from ..services.authorization import AuthorizationService
from ..services.incidents import IncidentService
from .auth import require_role
from .validation import validate_request

incidents_blueprint = Blueprint("incidents", __name__)
MUTATING_ROLES = ("admin", "manager", "operator")


def _actor():
    return g.current_user


def _service() -> IncidentService:
    return IncidentService(
        db.session,
        allow_uncertain_resolution=current_app.config.get("ALLOW_UNCERTAIN_RESOLUTION", False),
    )


def _allowed_sites() -> set[UUID]:
    return AuthorizationService(UserRepository(db.session), SiteRepository(db.session)).allowed_site_ids(_actor())


def _ip() -> str | None:
    return request.remote_addr


def _validate(schema, payload):
    try:
        return validate_request(schema, payload)
    except ApiError as error:
        if error.status_code == 400 and error.code == "validation_error":
            raise ApiError(error.code, error.message, 422, error.details) from error
        raise


def _csv_value(value):
    if value is None:
        return ""
    value = str(value)
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _filtered_incidents(*, export: bool = False):
    filters = _validate(IncidentSearch, request.args.to_dict())
    return filters, _service().list_incidents(
        _allowed_sites(), status=filters.status, label=filters.label,
        priority=filters.priority, site=filters.site, query=filters.q,
        from_=filters.from_, to=filters.to,
        limit=None if export else filters.limit + 1,
        cursor=None if export else filters.cursor,
    )


@incidents_blueprint.get("")
@require_role("admin", "manager", "operator", "viewer")
def list_incidents():
    filters, incidents = _filtered_incidents()
    has_more = len(incidents) > filters.limit
    page = incidents[:filters.limit]
    next_cursor = (
        encode_cursor(page[-1].created_at, page[-1].id)
        if has_more and page else None
    )
    return jsonify({
        "incidents": [_service().serialize(item) for item in page],
        "next_cursor": next_cursor,
        "page_size": filters.limit,
    })


@incidents_blueprint.get("/<string:incident_id>")
@require_role("admin", "manager", "operator", "viewer")
def get_incident(incident_id: str):
    service = _service()
    site_ids = _allowed_sites()
    incident = service.get_incident(incident_id, site_ids)
    service.record_view(_actor(), incident, _ip())
    return jsonify(service.detail(incident, site_ids))


@incidents_blueprint.post("")
@require_role(*MUTATING_ROLES)
def create_incident():
    payload = _validate(CreateIncidentRequest, request.get_json(silent=True))
    incident, created = _service().create(
        _actor(), _allowed_sites(), site_id=payload.site_id,
        source_id=payload.source_id, video_asset_id=payload.video_asset_id,
        detection_ids=payload.detection_ids, clip_start_s=payload.clip_start_s,
        clip_end_s=payload.clip_end_s, incident_type=payload.type, ip=_ip(),
    )
    return jsonify({"incident": _service().serialize(incident), "deduplicated": not created}), 201 if created else 200


@incidents_blueprint.patch("/<string:incident_id>/status")
@require_role(*MUTATING_ROLES)
def change_status(incident_id: str):
    payload = _validate(StatusRequest, request.get_json(silent=True))
    service = _service()
    incident = service.get_incident(incident_id, _allowed_sites())
    updated = service.change_status(_actor(), incident, payload.status, _ip(), payload.note)
    return jsonify({"incident": service.serialize(updated)})


@incidents_blueprint.patch("/<string:incident_id>/label")
@require_role(*MUTATING_ROLES)
def label_incident(incident_id: str):
    payload = _validate(LabelRequest, request.get_json(silent=True))
    service = _service()
    site_ids = _allowed_sites()
    incident = service.get_incident(incident_id, site_ids)
    updated = service.label(_actor(), incident, payload.review_label,
                            payload.related_incident_id, site_ids, _ip(), payload.note)
    return jsonify({"incident": service.serialize(updated)})


@incidents_blueprint.post("/<string:incident_id>/assign")
@require_role(*MUTATING_ROLES)
def assign_incident(incident_id: str):
    payload = _validate(AssignRequest, request.get_json(silent=True))
    service = _service()
    site_ids = _allowed_sites()
    incident = service.get_incident(incident_id, site_ids)
    updated = service.assign(_actor(), incident, payload.owner_user_id, site_ids, _ip())
    return jsonify({"incident": service.serialize(updated)})


@incidents_blueprint.post("/<string:incident_id>/notes")
@require_role(*MUTATING_ROLES)
def add_note(incident_id: str):
    payload = _validate(NoteRequest, request.get_json(silent=True))
    service = _service()
    incident = service.get_incident(incident_id, _allowed_sites())
    action = service.add_note(_actor(), incident, payload.text, _ip())
    return jsonify({"action": service.serialize_action(action, incident.short_code)}), 201


@incidents_blueprint.post("/<string:incident_id>/escalate")
@require_role(*MUTATING_ROLES)
def escalate(incident_id: str):
    payload = _validate(EscalateRequest, request.get_json(silent=True))
    service = _service()
    incident = service.get_incident(incident_id, _allowed_sites())
    updated = service.escalate(_actor(), incident, payload.reason, _ip())
    return jsonify({"incident": service.serialize(updated)})


@incidents_blueprint.get("/<string:incident_id>/actions")
@require_role("admin", "manager", "operator", "viewer")
def incident_actions(incident_id: str):
    service = _service()
    site_ids = _allowed_sites()
    incident = service.get_incident(incident_id, site_ids)
    service.record_view(_actor(), incident, _ip())
    return jsonify({"actions": [
        service.serialize_action(action, incident.short_code)
        for action in service.actions.for_incident(incident.id, site_ids)
    ]})


@incidents_blueprint.get("/<string:incident_id>/export.csv")
@require_role("admin", "manager", "operator", "viewer")
def export_incident(incident_id: str):
    service = _service()
    incident = service.get_incident(incident_id, _allowed_sites())
    site = db.session.get(Site, incident.site_id)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["id", "site", "type", "priority", "priority_reason", "status",
                     "review_label", "owner_user_id", "created_at", "updated_at"])
    writer.writerow([_csv_value(value) for value in (
        incident.short_code, site.name if site else "[deleted]", incident.type, incident.priority,
        incident.priority_reason, incident.status, incident.review_label,
        incident.owner_user_id, incident.created_at.isoformat(), incident.updated_at.isoformat(),
    )])
    service.record_export(
        _actor(), [incident], object_type="incident",
        object_id=incident.short_code, ip=_ip(), count=1,
    )
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="incident-{incident.short_code}.csv"'})


@incidents_blueprint.get("/export.csv")
@require_role("admin", "manager", "operator", "viewer")
def export_incidents():
    _filters, incidents = _filtered_incidents(export=True)
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["id", "site_id", "source_id", "type", "priority", "priority_reason",
                     "status", "review_label", "owner_user_id", "created_at", "updated_at"])
    for incident in incidents:
        writer.writerow([_csv_value(value) for value in (
            incident.short_code, incident.site_id, incident.source_id, incident.type,
            incident.priority, incident.priority_reason, incident.status,
            incident.review_label, incident.owner_user_id,
            incident.created_at.isoformat(), incident.updated_at.isoformat(),
        )])
    actor = _actor()
    _service().record_export(
        actor, incidents, object_type="incident_export",
        object_id="filtered", ip=_ip(), count=len(incidents),
    )
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="incidents.csv"'})
