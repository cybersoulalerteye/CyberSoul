"""Upload validation, private storage handoff, and authorized evidence access."""

from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy.orm import Session
from werkzeug.utils import secure_filename

from ..errors import ApiError
from ..models import ProcessingJob, Site, User, VideoAsset, VideoSource
from ..repositories.auth import AuditRepository
from ..repositories.incidents import (
    IncidentForAssetRepository,
    ProcessingJobRepository,
    VideoAssetRepository,
)
from ..storage.adapters import EvidenceStorage
from .incidents import IncidentService

ALLOWED_EXTENSIONS = {"mp4", "mov", "webm"}
BLOCKED_DOUBLE_SUFFIXES = {
    ".bat", ".cmd", ".com", ".dll", ".exe", ".htm", ".html",
    ".js", ".php", ".py", ".scr", ".sh", ".svg",
}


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

    def upload(
        self,
        actor: User,
        site_ids: set[UUID],
        *,
        site_id: UUID,
        source_id: UUID | None,
        stream: BinaryIO,
        original_name: str,
        max_bytes: int,
        storage: EvidenceStorage,
        ip: str | None,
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
                status="queued",
            )
            job = ProcessingJob(video_asset_id=asset_id, status="queued", progress_pct=0,
                                requested_by_user_id=actor.id)
            self.session.add_all([asset, job])
            self.session.flush()
            self.audit.record(
                action="evidence.uploaded", object_type="evidence", object_id=str(asset_id),
                user_id=actor.id, org_id=actor.org_id, ip=ip,
                details={"site_id": str(site_id), "size_bytes": size_bytes,
                         "status": "queued"},
            )
            self.audit.record(
                action="processing_job.queued", object_type="processing_job", object_id=str(job.id),
                user_id=actor.id, org_id=actor.org_id, ip=ip,
                details={"video_asset_id": str(asset_id)},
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
                      "progress_pct": job.progress_pct,
                      "attempts": job.attempts, "error_code": job.error_code,
                      "warnings": list(job.warnings_json or []),
                      "queued_at": job.queued_at.isoformat(),
                      "started_at": job.started_at.isoformat() if job.started_at else None,
                      "completed_at": job.completed_at.isoformat() if job.completed_at else None}
                     for job in jobs],
            "incidents": [IncidentService.serialize(incident) for incident in incidents],
        }

    def get_for_media(self, asset_id: UUID, site_ids: set[UUID]) -> VideoAsset:
        asset = self.assets.get_any(asset_id)
        if asset is None or asset.deleted_at is not None:
            raise ApiError("evidence_not_found", "Evidence not found.", 404)
        if asset.site_id not in site_ids:
            raise ApiError("forbidden", "You do not have permission to access this evidence.", 403)
        if not asset.storage_key:
            raise ApiError("media_not_found", "Media is not available.", 404)
        return asset

    def delete(self, actor: User, asset_id: UUID, site_ids: set[UUID], ip: str | None) -> VideoAsset:
        asset = self.assets.get_for_sites(asset_id, site_ids)
        if asset is None:
            raise ApiError("evidence_not_found", "Evidence not found.", 404)
        asset.deleted_at = datetime.now(timezone.utc)
        self.audit.record(
            action="evidence.deleted", object_type="evidence", object_id=str(asset.id),
            user_id=actor.id, org_id=actor.org_id, ip=ip,
            details={"soft_deleted": True},
        )
        self._commit()
        return asset

    @staticmethod
    def serialize_asset(asset: VideoAsset) -> dict:
        return {
            "id": str(asset.id), "site_id": str(asset.site_id),
            "source_id": str(asset.source_id) if asset.source_id else None,
            "original_name": asset.original_name, "size_bytes": asset.size_bytes,
            "duration_s": asset.duration_s,
            "captured_at": asset.captured_at.isoformat() if asset.captured_at else None,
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
        if any(suffix in ALLOWED_EXTENSIONS or suffix in BLOCKED_DOUBLE_SUFFIXES
               for suffix in suffixes[:-1]):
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
