"""Purge raw detections and report media eligible for reviewed deletion."""

import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import (
    Detection,
    EvidenceDeletionRequest,
    ProcessingJob,
    VideoAsset,
    WorkerTask,
)

logger = logging.getLogger(__name__)

RETENTION_POLICY_VERSION = "readme-08-v1"
PURGEABLE_DATASETS = ("raw_detections", "evidence_media")
INDEFINITE_DATASETS = ("incidents", "incident_actions", "audit_logs")


def _policy_record(
    retention_days: int, detection_retention_days: int,
) -> dict[str, object]:
    return {
        "version": RETENTION_POLICY_VERSION,
        "retention_days": retention_days,
        "detection_retention_days": detection_retention_days,
        "purgeable_datasets": list(PURGEABLE_DATASETS),
        "indefinite_datasets": list(INDEFINITE_DATASETS),
    }


class RetentionService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def purge_expired(
        self, retention_days: int, *, detection_retention_days: int = 30
    ) -> WorkerTask:
        started = datetime.now(timezone.utc)
        task = WorkerTask(
            id=uuid4(), task_type="retention_purge", status="processing",
            details_json={
                "retention_days": retention_days,
                "detection_retention_days": detection_retention_days,
                "retention_policy": _policy_record(
                    retention_days, detection_retention_days
                ),
                "media_eligible_for_review": 0,
                "media_blocked": 0,
                "detections_purged": 0,
            },
            started_at=started,
        )
        self.session.add(task)
        self.session.commit()

        cutoff = started - timedelta(days=retention_days)
        detection_cutoff = started - timedelta(days=detection_retention_days)
        detections_purged = 0
        media_eligible = 0
        media_blocked = 0
        try:
            detections_purged = self.session.execute(
                delete(Detection).where(Detection.created_at < detection_cutoff)
            ).rowcount or 0
            assets = list(self.session.scalars(
                select(VideoAsset)
                .where(
                    VideoAsset.created_at < cutoff,
                    VideoAsset.storage_key.is_not(None),
                    VideoAsset.deleted_at.is_(None),
                )
                .order_by(VideoAsset.created_at)
            ))
            for asset in assets:
                active_job = self.session.scalar(
                    select(ProcessingJob.id).where(
                        ProcessingJob.video_asset_id == asset.id,
                        ProcessingJob.status == "processing",
                    ).limit(1)
                )
                pending_request = self.session.scalar(
                    select(EvidenceDeletionRequest.id).where(
                        EvidenceDeletionRequest.video_asset_id == asset.id,
                        EvidenceDeletionRequest.status.in_(("pending", "approved")),
                    ).limit(1)
                )
                if active_job is not None or pending_request is not None:
                    media_blocked += 1
                    continue
                media_eligible += 1
            task.status = "completed"
            task.details_json = {
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(),
                "detection_retention_days": detection_retention_days,
                "detections_cutoff": detection_cutoff.isoformat(),
                "retention_policy": _policy_record(
                    retention_days, detection_retention_days
                ),
                "media_eligible_for_review": media_eligible,
                "media_blocked": media_blocked,
                "detections_purged": detections_purged,
            }
            task.completed_at = datetime.now(timezone.utc)
            self.session.commit()
            logger.info(
                "retention_purge_completed",
                extra={
                    "task_id": str(task.id),
                    "media_eligible_for_review": media_eligible,
                    "media_blocked": media_blocked,
                    "detections_purged": detections_purged,
                },
            )
            return task
        except Exception:
            self.session.rollback()
            task = self.session.get(WorkerTask, task.id)
            if task is not None:
                task.status = "failed"
                task.error_code = "retention_purge_failed"
                task.details_json = {
                    "retention_days": retention_days,
                    "cutoff": cutoff.isoformat(),
                    "detection_retention_days": detection_retention_days,
                    "detections_cutoff": detection_cutoff.isoformat(),
                    "retention_policy": _policy_record(
                        retention_days, detection_retention_days
                    ),
                    "media_eligible_for_review": media_eligible,
                    "media_blocked": media_blocked,
                    "detections_purged": detections_purged,
                }
                task.completed_at = datetime.now(timezone.utc)
                self.session.commit()
            logger.exception(
                "retention_purge_failed",
                extra={"task_id": str(task.id) if task else None},
            )
            raise
