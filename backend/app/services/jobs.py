"""Site-scoped processing-job status and manual retry operations."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models import ProcessingJob, User, VideoAsset
from ..repositories.auth import AuditRepository


class JobService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.audit = AuditRepository(session)

    def get(self, actor: User, allowed_sites: set[UUID], job_id: UUID) -> ProcessingJob:
        job = self.session.scalar(
            select(ProcessingJob).join(VideoAsset, ProcessingJob.video_asset_id == VideoAsset.id)
            .where(ProcessingJob.id == job_id, VideoAsset.site_id.in_(allowed_sites))
        ) if allowed_sites else None
        if job is None:
            raise ApiError("not_found", "Processing job not found.", 404)
        return job

    def retry(self, actor: User, allowed_sites: set[UUID], job_id: UUID,
              ip: str | None) -> ProcessingJob:
        job = self.get(actor, allowed_sites, job_id)
        if job.status != "failed":
            raise ApiError("job_not_retryable", "Only failed processing jobs can be retried.", 409,
                           {"status": job.status})
        asset = self.session.get(VideoAsset, job.video_asset_id)
        if asset is None or asset.deleted_at is not None:
            raise ApiError("evidence_unavailable", "Recorded evidence is no longer available.", 409)
        retry = ProcessingJob(
            video_asset_id=asset.id,
            status="queued",
            progress_pct=0,
            requested_by_user_id=actor.id,
            model_id=job.model_id,
        )
        try:
            self.session.add(retry)
            self.session.flush()
            asset.status = "queued"
            self.audit.record(
                action="processing_job.retry_requested",
                object_type="processing_job",
                object_id=str(job.id),
                user_id=actor.id,
                org_id=actor.org_id,
                ip=ip,
                details={
                    "previous_attempts": job.attempts,
                    "new_job_id": str(retry.id),
                    "model_id": retry.model_id,
                },
            )
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return retry

    @staticmethod
    def serialize(job: ProcessingJob) -> dict:
        return {
            "id": str(job.id), "video_asset_id": str(job.video_asset_id),
            "model_id": job.model_id,
            "status": job.status, "progress_pct": job.progress_pct,
            "attempts": job.attempts, "error_code": job.error_code,
            "warnings": list(job.warnings_json or []),
            "queued_at": job.queued_at.isoformat(),
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        }
