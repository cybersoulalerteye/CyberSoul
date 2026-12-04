"""Scheduled, recorded purge of expired private media."""

import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import (
    Detection,
    EvidenceDeletionRequest,
    ProcessingJob,
    Site,
    VideoAsset,
    WorkerTask,
)
from ..repositories.auth import AuditRepository
from ..storage.adapters import EvidenceStorage
from .media_deletion import remove_asset_media

logger = logging.getLogger(__name__)


class RetentionService:
    def __init__(self, session: Session, storage: EvidenceStorage) -> None:
        self.session = session
        self.storage = storage

    def purge_expired(
        self, retention_days: int, *, detection_retention_days: int = 30
    ) -> WorkerTask:
        started = datetime.now(timezone.utc)
        task = WorkerTask(
            id=uuid4(), task_type="retention_purge", status="processing",
            details_json={
                "retention_days": retention_days,
                "detection_retention_days": detection_retention_days,
                "purged": 0,
                "detections_purged": 0, "skipped": 0,
            },
            started_at=started,
        )
        self.session.add(task)
        self.session.commit()

        cutoff = started - timedelta(days=retention_days)
        detection_cutoff = started - timedelta(days=detection_retention_days)
        purged = 0
        detections_purged = 0
        skipped = 0
        try:
            detections_purged = self.session.execute(
                delete(Detection).where(Detection.created_at < detection_cutoff)
            ).rowcount or 0
            assets = list(self.session.scalars(
                select(VideoAsset)
                .where(
                    VideoAsset.created_at < cutoff,
                    (VideoAsset.storage_key.is_not(None) | VideoAsset.deleted_at.is_(None)),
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
                    skipped += 1
                    continue
                remove_asset_media(self.session, self.storage, asset)
                site = self.session.get(Site, asset.site_id)
                asset.storage_key = None
                asset.deleted_at = asset.deleted_at or datetime.now(timezone.utc)
                AuditRepository(self.session).record(
                    action="retention_change",
                    object_type="video_asset",
                    object_id=str(asset.id),
                    user_id=None,
                    org_id=site.org_id if site else None,
                    ip=None,
                    details={
                        "operation": "retention_purge",
                        "retention_days": retention_days,
                        "cutoff": cutoff.isoformat(),
                        "irreversible": True,
                    },
                )
                self.session.commit()
                purged += 1
            task.status = "completed"
            task.details_json = {
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(),
                "detection_retention_days": detection_retention_days,
                "detections_cutoff": detection_cutoff.isoformat(),
                "purged": purged,
                "detections_purged": detections_purged,
                "skipped": skipped,
            }
            task.completed_at = datetime.now(timezone.utc)
            self.session.commit()
            logger.info(
                "retention_purge_completed",
                extra={
                    "task_id": str(task.id), "purged": purged,
                    "detections_purged": detections_purged, "skipped": skipped,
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
                    "purged": purged,
                    "detections_purged": detections_purged,
                    "skipped": skipped,
                }
                task.completed_at = datetime.now(timezone.utc)
                self.session.commit()
            logger.exception(
                "retention_purge_failed",
                extra={"task_id": str(task.id) if task else None},
            )
            raise
