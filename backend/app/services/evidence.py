"""Upload validation, private storage handoff, and authorized evidence access."""

from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy.orm import Session
from sqlalchemy import select
from werkzeug.utils import secure_filename

from ..errors import ApiError
from ..models import (
    EvidenceDeletionRequest,
    ProcessingJob,
    Site,
    User,
    VideoAsset,
    VideoSource,
)
from ..repositories.auth import AuditRepository
from ..repositories.incidents import (
    IncidentForAssetRepository,
    ProcessingJobRepository,
    VideoAssetRepository,
)
from ..storage.adapters import EvidenceStorage
from .media_deletion import remove_asset_media
from .model_registry import ModelRegistry
from .incidents import IncidentService

ALLOWED_EXTENSIONS = {"mp4", "mov", "webm"}


class EvidenceService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.assets = VideoAssetRepository(session)
        self.jobs = ProcessingJobRepository(session)
        self.incidents = IncidentForAssetRepository(session)
        self.audit = AuditRepository(session)

    def record_access(self, actor: User, asset: VideoAsset, *, download: bool,
                      thumbnail: bool, ip: str | None) -> None:
        self.audit.record(action="footage_export" if download else "footage_view",
                          object_type="video_asset", object_id=str(asset.id),
                          user_id=actor.id, org_id=actor.org_id, ip=ip,
                          details={"media_kind": "thumbnail" if thumbnail else "original",
                                   "download": download})
        self._commit()

    @staticmethod
    def resolve_model_id(detector_backend: str, detector_model_path: str | None) -> str:
        try:
            return ModelRegistry().resolve_active(detector_backend, detector_model_path)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ApiError("model_not_registered", "Configured detector model is not registered for processing.", 503) from exc

    def upload(
        self,
        actor: User,
        site_ids: set[UUID],
        *,
        site_id: UUID,
        source_id: UUID | None,
        captured_at: datetime | None,
        notes: str | None,
        stream: BinaryIO,
        original_name: str,
        max_bytes: int,
        storage: EvidenceStorage,
        ip: str | None,
        model_id: str = "stub-v1",
    ) -> tuple[VideoAsset, ProcessingJob]:
        self._require_operator(actor)
        if site_id not in site_ids:
            raise ApiError("forbidden", "You do not have permission to upload to this site.", 403)
        site = self.session.get(Site, site_id)
        if site is None or site.org_id != actor.org_id:
            raise ApiError("site_not_found", "Site not found.", 404)
        if source_id is not None:
            source = self.session.get(VideoSource, source_id)
            if source is None or source.site_id != site_id:
                raise ApiError("invalid_source", "Source does not belong to this site.", 422)

        sanitized_name, extension = self._validate_name(original_name)
        size_bytes = self._measure_stream(stream, max_bytes)
        self._validate_content(stream, extension)

        asset_id = uuid4()
        media_key: str | None = None
        try:
            stream.seek(0)
            media_key = storage.save(
                stream, media_id=f"{actor.org_id}/{asset_id}", suffix=extension
            )
            asset = VideoAsset(
                id=asset_id,
                site_id=site_id,
                source_id=source_id,
                filename=f"{asset_id}.{extension}",
                storage_key=media_key,
                original_name=sanitized_name,
                size_bytes=size_bytes,
                captured_at=captured_at,
                notes=notes.strip() if notes else None,
                status="queued",
            )
            job = ProcessingJob(video_asset_id=asset_id, status="queued", progress_pct=0,
                                requested_by_user_id=actor.id, model_id=model_id)
            self.session.add(asset)
            self.session.flush()
            self.session.add(job)
            self.session.flush()
            self.audit.record(
                action="evidence.uploaded", object_type="evidence", object_id=str(asset_id),
                user_id=actor.id, org_id=actor.org_id, ip=ip,
                details={"site_id": str(site_id), "size_bytes": size_bytes,
                         "status": "queued", "model_id": job.model_id},
            )
            self.audit.record(
                action="processing_job.queued", object_type="processing_job", object_id=str(job.id),
                user_id=actor.id, org_id=actor.org_id, ip=ip,
                details={"video_asset_id": str(asset_id), "model_id": job.model_id},
            )
            self.session.commit()
            return asset, job
        except Exception:
            self.session.rollback()
            if media_key is not None:
                try:
                    storage.delete(media_key)
                except OSError:
                    pass
            raise

    def list_assets(self, site_ids: set[UUID], *, site: UUID | None, source_id: UUID | None,
                    status: str | None, query: str | None, limit: int) -> list[VideoAsset]:
        if site is not None and site not in site_ids:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
        return self.assets.list_for_sites(
            site_ids, status=status, site_id=site, source_id=source_id,
            query=query, limit=limit,
        )

    def get_metadata(self, asset_id: UUID, site_ids: set[UUID]) -> dict:
        asset = self.assets.get_for_sites(asset_id, site_ids)
        if asset is None:
            raise ApiError("evidence_not_found", "Evidence not found.", 404)
        jobs = self.jobs.for_video_asset(asset.id, site_ids)
        incidents = self.incidents.for_video_asset(asset.id, site_ids)
        return {
            "evidence": self.serialize_asset(asset),
            "jobs": [{"id": str(job.id), "status": job.status,
                      "model_id": job.model_id,
                      "progress_pct": job.progress_pct,
                      "attempts": job.attempts, "error_code": job.error_code,
                      "warnings": list(job.warnings_json or []),
                      "queued_at": job.queued_at.isoformat(),
                      "started_at": job.started_at.isoformat() if job.started_at else None,
                      "completed_at": job.completed_at.isoformat() if job.completed_at else None}
                     for job in jobs],
            "incidents": [IncidentService.serialize(incident) for incident in incidents],
        }

    def get_for_media(
        self, asset_id: UUID, site_ids: set[UUID], org_id: UUID,
    ) -> VideoAsset:
        asset = self.assets.get_any(asset_id)
        if asset is None or asset.deleted_at is not None:
            raise ApiError("evidence_not_found", "Evidence not found.", 404)
        site = self.session.get(Site, asset.site_id)
        if site is None or site.org_id != org_id:
            raise ApiError("evidence_not_found", "Evidence not found.", 404)
        if asset.site_id not in site_ids:
            raise ApiError("forbidden", "You do not have permission to access this evidence.", 403)
        if not asset.storage_key:
            raise ApiError("media_not_found", "Media is not available.", 404)
        return asset

    def request_deletion(
        self, actor: User, asset_id: UUID, site_ids: set[UUID], reason: str, ip: str | None,
    ) -> EvidenceDeletionRequest:
        asset = self.assets.get_for_sites(asset_id, site_ids)
        if asset is None:
            raise ApiError("evidence_not_found", "Evidence not found.", 404)
        deletion_request = EvidenceDeletionRequest(
            video_asset_id=asset.id,
            requested_by_user_id=actor.id,
            reason=reason,
            status="pending",
        )
        self.session.add(deletion_request)
        self.session.flush()
        self.audit.record(
            action="delete_request", object_type="evidence_deletion_request",
            object_id=str(deletion_request.id),
            user_id=actor.id, org_id=actor.org_id, ip=ip,
            details={
                "asset_id": str(asset.id),
                "reason_length": len(reason),
                "status": "pending",
            },
        )
        self._commit()
        return deletion_request

    def approve_deletion(
        self, actor: User, request_id: UUID, site_ids: set[UUID], *,
        approval_reason: str, storage: EvidenceStorage, ip: str | None,
    ) -> EvidenceDeletionRequest:
        deletion_request = self.session.get(EvidenceDeletionRequest, request_id)
        if deletion_request is None:
            raise ApiError("deletion_request_not_found", "Deletion request not found.", 404)
        asset = self.assets.get_for_sites(deletion_request.video_asset_id, site_ids)
        if asset is None:
            raise ApiError("deletion_request_not_found", "Deletion request not found.", 404)
        if deletion_request.status == "completed":
            raise ApiError("deletion_already_completed", "Evidence deletion is already complete.", 409)
        if deletion_request.status == "pending":
            if deletion_request.requested_by_user_id == actor.id:
                raise ApiError(
                    "separation_of_duties_required",
                    "A different administrator must approve this deletion request.",
                    409,
                )
            deletion_request.status = "approved"
            deletion_request.approved_by_user_id = actor.id
            deletion_request.approval_reason = approval_reason
            deletion_request.reviewed_at = datetime.now(timezone.utc)
            self.audit.record(
                action="delete_request", object_type="evidence_deletion_request",
                object_id=str(deletion_request.id), user_id=actor.id,
                org_id=actor.org_id, ip=ip,
                details={"asset_id": str(asset.id), "status": "approved",
                         "approval_reason_length": len(approval_reason)},
            )
            self._commit()
        elif deletion_request.approved_by_user_id != actor.id:
            raise ApiError(
                "deletion_approval_owned",
                "Only the approving administrator can retry this deletion.",
                403,
            )

        remove_asset_media(self.session, storage, asset)
        asset.storage_key = None
        asset.deleted_at = datetime.now(timezone.utc)
        deletion_request.status = "completed"
        deletion_request.completed_at = datetime.now(timezone.utc)
        self.audit.record(
            action="evidence.deleted", object_type="evidence",
            object_id=str(asset.id), user_id=actor.id, org_id=actor.org_id, ip=ip,
            details={
                "deletion_request_id": str(deletion_request.id),
                "requested_by_user_id": str(deletion_request.requested_by_user_id),
                "approved_by_user_id": str(actor.id),
                "request_reason_length": len(deletion_request.reason),
                "approval_reason_length": (
                    len(deletion_request.approval_reason)
                    if deletion_request.approval_reason else 0
                ),
                "irreversible": True,
            },
        )
        self._commit()
        return deletion_request

    def list_deletion_requests(self, site_ids: set[UUID]) -> list[EvidenceDeletionRequest]:
        if not site_ids:
            return []
        return list(self.session.scalars(
            select(EvidenceDeletionRequest)
            .join(VideoAsset, VideoAsset.id == EvidenceDeletionRequest.video_asset_id)
            .where(VideoAsset.site_id.in_(site_ids))
            .order_by(EvidenceDeletionRequest.requested_at.desc())
        ))

    @staticmethod
    def serialize_deletion_request(deletion_request: EvidenceDeletionRequest) -> dict:
        return {
            "id": str(deletion_request.id),
            "video_asset_id": str(deletion_request.video_asset_id),
            "requested_by_user_id": str(deletion_request.requested_by_user_id),
            "approved_by_user_id": (
                str(deletion_request.approved_by_user_id)
                if deletion_request.approved_by_user_id else None
            ),
            "reason": deletion_request.reason,
            "approval_reason": deletion_request.approval_reason,
            "status": deletion_request.status,
            "requested_at": deletion_request.requested_at.isoformat(),
            "reviewed_at": (
                deletion_request.reviewed_at.isoformat()
                if deletion_request.reviewed_at else None
            ),
            "completed_at": (
                deletion_request.completed_at.isoformat()
                if deletion_request.completed_at else None
            ),
        }

    @staticmethod
    def serialize_asset(asset: VideoAsset) -> dict:
        return {
            "id": str(asset.id), "site_id": str(asset.site_id),
            "source_id": str(asset.source_id) if asset.source_id else None,
            "original_name": asset.original_name, "size_bytes": asset.size_bytes,
            "duration_s": float(asset.duration_s) if asset.duration_s is not None else None,
            "captured_at": asset.captured_at.isoformat() if asset.captured_at else None,
            "notes": asset.notes,
            "status": asset.status, "created_at": asset.created_at.isoformat(),
        }

    @staticmethod
    def _validate_name(original_name: str) -> tuple[str, str]:
        if not isinstance(original_name, str) or "\x00" in original_name or len(original_name) > 1024:
            raise ApiError("invalid_filename", "The uploaded filename is invalid.", 422)
        if "/" in original_name or "\\" in original_name or original_name.strip() in {".", ".."}:
            raise ApiError("invalid_filename", "Path components are not allowed in filenames.", 422)
        basename = original_name.strip()
        safe_name = secure_filename(basename)[:255]
        extension = Path(safe_name).suffix.lower()
        if not safe_name or extension[1:] not in ALLOWED_EXTENSIONS:
            raise ApiError("unsupported_media_type", "Allowed file types are mp4, mov, and webm.", 415)
        suffixes = [suffix.lower() for suffix in Path(safe_name).suffixes]
        if len(suffixes) > 1:
            raise ApiError("invalid_filename", "Double extensions are not allowed.", 415)
        return safe_name, extension[1:]

    @staticmethod
    def _measure_stream(stream: BinaryIO, max_bytes: int) -> int:
        try:
            stream.seek(0, 2)
            size = stream.tell()
            stream.seek(0)
        except (OSError, AttributeError) as exc:
            raise ApiError("invalid_upload", "The uploaded file could not be read.", 422) from exc
        if size <= 0:
            raise ApiError("invalid_upload", "The uploaded file is empty.", 422)
        if size > max_bytes:
            raise ApiError("upload_too_large", "The uploaded file exceeds the configured size limit.", 413,
                           {"max_bytes": max_bytes})
        return size

    @staticmethod
    def _validate_content(stream: BinaryIO, extension: str) -> None:
        stream.seek(0)
        header = stream.read(65536)
        stream.seek(0)
        valid = False
        if extension in {"mp4", "mov"} and len(header) >= 12 and header[4:8] == b"ftyp":
            quicktime_brand = header[8:12] == b"qt  "
            valid = quicktime_brand if extension == "mov" else not quicktime_brand
        elif extension == "webm" and header.startswith(b"\x1a\x45\xdf\xa3"):
            valid = b"\x42\x82" in header and b"webm" in header
        if not valid:
            raise ApiError("content_type_mismatch", "The file content does not match its extension.", 415)

    def _require_operator(self, actor: User) -> None:
        if actor.role == "viewer":
            raise ApiError("forbidden", "You do not have permission to upload evidence.", 403)

    def _commit(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
