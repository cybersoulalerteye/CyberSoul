"""Authenticated API for configuring and previewing incident rules."""

from datetime import datetime, timezone
from uuid import UUID

from flask import Blueprint, g, jsonify, request
from ..errors import ApiError
from ..extensions import db
from ..models import Site
from ..rules.priority import evaluate_detections
from ..schemas.rules import RuleCreate, RulePatch, RulePreview
from ..services.authorization import AuthorizationService
from ..repositories.auth import SiteRepository, UserRepository
from ..services.rules import RuleService
from .auth import require_role
from .validation import validate_request

rules_blueprint = Blueprint("rules", __name__)
WRITE_ROLES = ("admin", "manager")


def _scope() -> set[UUID]:
    actor = g.current_user
    return AuthorizationService(UserRepository(db.session), SiteRepository(db.session)).allowed_site_ids(actor)


def _service() -> RuleService:
    return RuleService(db.session)


def _ip() -> str | None:
    return request.remote_addr


def _payload(schema):
    try:
        return validate_request(schema, request.get_json(silent=True))
    except ApiError as error:
        if error.status_code == 400 and error.code == "validation_error":
            raise ApiError(error.code, error.message, 422, error.details) from error
        raise


def _rule_values(payload) -> dict:
    data = payload.model_dump(exclude_unset=True)
    if "zone" in data and data["zone"] is not None:
        data["zone"] = {"polygon": [point.model_dump() if hasattr(point, "model_dump") else point for point in payload.zone.polygon]}
    if "time_window" in data:
        data["time_window"] = (
            payload.time_window.model_dump(by_alias=True)
            if payload.time_window is not None else None
        )
    return data


@rules_blueprint.get("")
@require_role("admin", "manager", "operator", "viewer")
def list_rules():
    service = _service()
    return jsonify({"rules": [service.serialize(rule) for rule in service.list(g.current_user, _scope())]})


@rules_blueprint.post("")
@require_role(*WRITE_ROLES)
def create_rule():
    payload = _payload(RuleCreate)
    rule, overlap = _service().create(g.current_user, _scope(), _rule_values(payload), _ip())
    return jsonify({"rule": _service().serialize(rule),
                    "warning": "An enabled rule for this event and scope already exists." if overlap else None}), 201


@rules_blueprint.get("/<uuid:rule_id>")
@require_role("admin", "manager", "operator", "viewer")
def get_rule(rule_id: UUID):
    rule = _service().get(g.current_user, rule_id, _scope())
    return jsonify({"rule": _service().serialize(rule)})


@rules_blueprint.patch("/<uuid:rule_id>")
@require_role(*WRITE_ROLES)
def update_rule(rule_id: UUID):
    payload = _payload(RulePatch)
    changes = _rule_values(payload)
    if not changes:
        raise ApiError("validation_error", "Provide at least one rule field to update.", 422)
    if "zone" in payload.model_fields_set and payload.zone is None:
        raise ApiError("validation_error", "A rule zone cannot be cleared.", 422)
    nullable_for_clear = {"time_window"}
    for field in payload.model_fields_set - nullable_for_clear:
        if getattr(payload, field) is None:
            raise ApiError("validation_error", f"{field} cannot be cleared.", 422)
    if payload.name is not None and not payload.name.strip():
        raise ApiError("validation_error", "Rule name cannot be blank.", 422)
    if payload.name is not None:
        changes["name"] = payload.name.strip()
    rule = _service().get(g.current_user, rule_id, _scope())
    rule = _service().update(g.current_user, rule, changes, _ip())
    return jsonify({"rule": _service().serialize(rule)})


@rules_blueprint.post("/<uuid:rule_id>/preview")
@require_role("admin", "manager", "operator", "viewer")
def preview_rule(rule_id: UUID):
    payload = _payload(RulePreview)
    service = _service()
    rule = service.get(g.current_user, rule_id, _scope())
    if not rule.enabled:
        raise ApiError("rule_disabled", "Disabled rules cannot be evaluated.", 422)
    site_id = rule.site_id or payload.site_id
    if rule.site_id is not None and payload.site_id is not None and payload.site_id != rule.site_id:
        raise ApiError("validation_error", "site_id must match the rule scope.", 422)
    if site_id is not None and site_id not in _scope():
        raise ApiError("forbidden", "You do not have permission to preview this site.", 403)
    site = db.session.get(Site, site_id) if site_id else None
    if site is not None and site.org_id != g.current_user.org_id:
        raise ApiError("not_found", "Site not found.", 404)
    timezone_name = site.timezone if site else "UTC"
    at = datetime.fromisoformat(payload.timestamp.replace("Z", "+00:00")) if payload.timestamp else datetime.now(timezone.utc)
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    detections = [item.model_dump() for item in payload.detections]
    candidates = evaluate_detections(rule, detections, at=at, timezone_name=timezone_name)
    return jsonify({"dry_run": True, "candidate_count": len(candidates), "candidates": [
        {"track_id": item.tracker_id, "start_s": item.start_s, "end_s": item.end_s,
         "persistence_s": item.persistence_s, "priority": item.priority,
         "priority_reason": item.priority_reason, "rule_id": item.rule_id}
        for item in candidates
    ]})
