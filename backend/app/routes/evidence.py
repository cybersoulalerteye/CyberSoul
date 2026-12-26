"""Upload and authorized retrieval endpoints for recorded evidence."""

from pathlib import Path
from uuid import UUID

from flask import Blueprint, Response, current_app, g, jsonify, request, send_file

from ..errors import ApiError
from ..extensions import db
from ..repositories.auth import SiteRepository, UserRepository
from ..schemas.evidence import (
    DeletionApprovalRequest,
    DeletionReasonRequest,
    EvidenceListFilters,
    EvidenceUploadFields,
)
from ..services.authorization import AuthorizationService
from ..services.evidence import EvidenceService
from .auth import require_role
from .validation import validate_request

evidence_blueprint = Blueprint("evidence", __name__)
UPLOAD_ROLES = ("admin", "manager", "operator")


def _service() -> EvidenceService:
    return EvidenceService(db.session)


def _actor():
    return g.current_user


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


def _private_headers(response: Response) -> Response:
    response.headers["Cache-Control"] = "private, no-store, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


def _send_asset(asset_id: UUID, *, thumbnail: bool):
    asset = _service().get_for_media(
        asset_id, _allowed_sites(), _actor().org_id
    )
    download = not thumbnail and request.args.get("download", "false").lower() in {"1", "true", "yes"}
    storage = current_app.extensions["evidence_storage"]
    try:
        stream = storage.open_thumbnail(asset.storage_key) if thumbnail else storage.open(asset.storage_key)
    except (FileNotFoundError, OSError, ValueError) as exc:
        current_app.logger.info("Authorized evidence media is unavailable (asset %s).", asset.id)
        raise ApiError("media_not_found", "Media is not available.", 404) from exc

    try:
        _service().record_access(_actor(), asset, download=download,
                                 thumbnail=thumbnail, ip=_ip())
    except Exception:
        stream.close()
        db.session.rollback()
        raise

    extension = "jpg" if thumbnail else Path(asset.storage_key).suffix.lower().lstrip(".")
    mimetype = "image/jpeg" if thumbnail else {
        "mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm",
    }.get(extension, "application/octet-stream")
    response = send_file(
        stream,
        mimetype=mimetype,
        as_attachment=download,
        download_name="thumbnail.jpg" if thumbnail else f"{asset.id}.{extension}",
        conditional=False,
        etag=False,
        max_age=0,
    )
    return _private_headers(response)


@evidence_blueprint.post("")
@require_role(*UPLOAD_ROLES)
def upload_evidence():
    if set(request.files.keys()) != {"file"} or len(request.files.getlist("file")) != 1:
        raise ApiError("invalid_upload", "Upload exactly one file in the 'file' field.", 422)
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        raise ApiError("invalid_upload", "A file is required.", 422)
    fields = _validate(EvidenceUploadFields, request.form.to_dict())
    max_bytes = int(current_app.config["MAX_UPLOAD_MB"]) * 1024 * 1024
    service = _service()
    model_id = service.resolve_model_id(
        str(current_app.config["DETECTOR_BACKEND"]),
        current_app.config.get("DETECTOR_MODEL_PATH"),
    )
    asset, job = service.upload(
        _actor(), _allowed_sites(), site_id=fields.site_id, source_id=fields.source_id,
        captured_at=fields.captured_at, notes=fields.notes,
        stream=uploaded.stream, original_name=uploaded.filename, max_bytes=max_bytes,
        storage=current_app.extensions["evidence_storage"], ip=_ip(), model_id=model_id,
    )
    return jsonify({
        "id": str(asset.id), "status": "queued", "job_id": str(job.id),
        "model_id": job.model_id,
    }), 202


@evidence_blueprint.get("")
@require_role("admin", "manager", "operator", "viewer")
def list_evidence():
    filters = _validate(EvidenceListFilters, request.args.to_dict())
    assets = _service().list_assets(
        _allowed_sites(), site=filters.site, source_id=filters.source_id,
        status=filters.status, query=filters.q, limit=filters.limit,
    )
    return jsonify({"evidence": [EvidenceService.serialize_asset(asset) for asset in assets]})


@evidence_blueprint.get("/<uuid:asset_id>")
@require_role("admin", "manager", "operator", "viewer")
def evidence_metadata(asset_id: UUID):
    return jsonify(_service().get_metadata(asset_id, _allowed_sites()))


@evidence_blueprint.get("/<uuid:asset_id>/media")
@require_role("admin", "manager", "operator", "viewer")
def evidence_media(asset_id: UUID):
    return _send_asset(asset_id, thumbnail=False)


@evidence_blueprint.get("/<uuid:asset_id>/thumbnail")
@require_role("admin", "manager", "operator", "viewer")
def evidence_thumbnail(asset_id: UUID):
    return _send_asset(asset_id, thumbnail=True)


@evidence_blueprint.delete("/<uuid:asset_id>")
@require_role(*UPLOAD_ROLES)
def delete_evidence(asset_id: UUID):
    payload = validate_request(DeletionReasonRequest, request.get_json(silent=True))
    deletion_request = _service().request_deletion(
        _actor(), asset_id, _allowed_sites(), payload.reason.strip(), _ip(),
    )
    return jsonify({
        "deletion_request": EvidenceService.serialize_deletion_request(deletion_request),
        "irreversible_note": "Media is removed only after a different administrator approves the request.",
    }), 202


@evidence_blueprint.get("/deletion-requests")
@require_role("admin", "manager", "operator")
def list_deletion_requests():
    requests = _service().list_deletion_requests(_allowed_sites())
    return jsonify({
        "deletion_requests": [
            EvidenceService.serialize_deletion_request(item) for item in requests
        ],
    })


@evidence_blueprint.post("/deletion-requests/<uuid:request_id>/approve")
@require_role("admin")
def approve_deletion(request_id: UUID):
    payload = validate_request(DeletionApprovalRequest, request.get_json(silent=True))
    deletion_request = _service().approve_deletion(
        _actor(), request_id, _allowed_sites(),
        approval_reason=payload.approval_reason.strip(),
        storage=current_app.extensions["evidence_storage"], ip=_ip(),
    )
    return jsonify({
        "deletion_request": EvidenceService.serialize_deletion_request(deletion_request),
        "irreversible_note": "The original media was permanently removed; metadata and audit history remain.",
    })
