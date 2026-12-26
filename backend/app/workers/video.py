"""Polling worker for queued recorded-video processing jobs."""

import logging
import math
import os
import shutil
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from threading import Event
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..detection.adapters import (
    ByteTrackAdapter,
    SimpleIoUTracker,
    StubDetector,
    YoloDetector,
)
from ..models import Detection, ProcessingJob, Site, User, VideoAsset, WorkerHeartbeat
from ..repositories.auth import AuditRepository
from ..services.rule_evaluation import RuleEvaluationService
from ..services.model_registry import ModelRegistry
from ..storage.adapters import EvidenceStorage

logger = logging.getLogger(__name__)


class WorkerFailure(Exception):
    def __init__(self, error_code: str) -> None:
        super().__init__(error_code)
        self.error_code = error_code


class VideoJobWorker:
    """Claim and process one queued job at a time on this worker instance."""

    def __init__(self, session: Session, storage: EvidenceStorage, *, detector_backend: str = "stub",
                 detector_model_path: str | None = None, detector_fixture_path: str | None = None,
                 detector_conf: float = 0.25,
                 detector_device: str = "cpu", detector_imgsz: int = 640, sample_fps: float = 2,
                 tracker_backend: str = "none",
                 max_attempts: int = 3, progress_every: int = 10,
                 worker_id: str | None = None) -> None:
        self.session = session
        self.storage = storage
        self.detector_backend = detector_backend
        self.detector_model_path = detector_model_path
        self.detector_fixture_path = detector_fixture_path
        self.detector_conf = detector_conf
        self.detector_device = detector_device
        self.detector_imgsz = detector_imgsz
        self.tracker_backend = tracker_backend
        self.sample_fps = sample_fps
        self.max_attempts = max_attempts
        self.progress_every = max(1, progress_every)
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self._detector_instance = None
        self._detector_instances: dict[str, Any] = {}
        self.model_registry = ModelRegistry()
        if sample_fps <= 0 or max_attempts < 1:
            raise ValueError("Worker sample rate and max attempts must be positive")

    def run_once(self) -> bool:
        job = self.claim_next()
        if job is None:
            self._heartbeat(None)
            return False
        logger.info("processing_job_claimed", extra={"job_id": str(job.id), "asset_id": str(job.video_asset_id),
                                                      "attempt": job.attempts, "model_id": job.model_id,
                                                      "worker_id": self.worker_id})
        try:
            self._process(job.id)
            return True
        except WorkerFailure as error:
            self._handle_failure(job.id, error.error_code, retryable=True)
        except Exception:
            logger.exception("processing_job_failed", extra={"job_id": str(job.id),
                                                               "asset_id": str(job.video_asset_id),
                                                               "worker_id": self.worker_id})
            self._handle_failure(job.id, "processing_error", retryable=True)
        return True

    def claim_next(self) -> ProcessingJob | None:
        """Use a row lock and conditional UPDATE so competing workers cannot double-claim."""
        try:
            statement = (select(ProcessingJob.id)
                         .where(ProcessingJob.status == "queued")
                         .order_by(ProcessingJob.queued_at, ProcessingJob.id)
                         .limit(1).with_for_update(skip_locked=True))
            job_id = self.session.scalar(statement)
            if job_id is None:
                self.session.rollback()
                return None
            now = datetime.now(timezone.utc)
            result = self.session.execute(
                update(ProcessingJob)
                .where(ProcessingJob.id == job_id, ProcessingJob.status == "queued")
                .values(status="processing", started_at=now, completed_at=None,
                        progress_pct=0, attempts=ProcessingJob.attempts + 1, error_code=None)
                .execution_options(synchronize_session=False)
            )
            if result.rowcount != 1:
                self.session.rollback()
                return None
            job = self.session.get(ProcessingJob, job_id)
            asset = self.session.get(VideoAsset, job.video_asset_id)
            if asset:
                asset.status = "processing"
            self._heartbeat(job_id)
            self.session.commit()
            self.session.refresh(job)
            return job
        except Exception:
            self.session.rollback()
            raise

    def _process(self, job_id: UUID) -> None:
        job = self.session.get(ProcessingJob, job_id)
        asset = self.session.get(VideoAsset, job.video_asset_id) if job else None
        if job is None or asset is None or asset.deleted_at is not None:
            raise WorkerFailure("evidence_unavailable")
        if not asset.storage_key:
            raise WorkerFailure("evidence_unavailable")

        self.session.execute(delete(Detection).where(Detection.processing_job_id == job.id))
        self.session.commit()
        detector = self._detector(job.model_id)
        tracker = self._tracker()
        extension = Path(asset.filename).suffix.lower()
        if extension not in {".mp4", ".mov", ".webm"}:
            raise WorkerFailure("unsupported_video")

        try:
            import cv2
        except ImportError as exc:
            raise WorkerFailure("worker_dependency_missing") from exc

        frames_processed = 0
        sampled_frames = 0
        detector_successes = 0
        detector_errors = 0
        detections_count = 0
        warnings: set[str] = set()
        batch: list[Detection] = []
        with tempfile.TemporaryDirectory(prefix="alerteye-worker-") as temp_dir:
            temp_path = Path(temp_dir) / f"source{extension}"
            try:
                with self.storage.open(asset.storage_key) as source, temp_path.open("wb") as target:
                    shutil.copyfileobj(source, target, length=1024 * 1024)
                try:
                    os.chmod(temp_path, 0o600)
                except OSError:
                    pass
            except FileNotFoundError as exc:
                raise WorkerFailure("evidence_unavailable") from exc
            capture = cv2.VideoCapture(str(temp_path))
            try:
                if not capture.isOpened():
                    raise WorkerFailure("unreadable_video")
                fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
                source_fps_available = math.isfinite(fps) and fps > 0
                if not source_fps_available:
                    fps = self.sample_fps
                    warnings.add("source_fps_unavailable")
                frame_total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                if source_fps_available and frame_total > 0:
                    asset.duration_s = Decimal(str(frame_total / fps))
                stride = max(1, round(fps / self.sample_fps))
                frame_index = 0
                while True:
                    ok, frame = capture.read()
                    if not ok:
                        if frame_index == 0:
                            raise WorkerFailure("unreadable_video")
                        if frame_total and frame_index < frame_total - 1:
                            warnings.add("video_decode_ended_early")
                        break
                    if frame_index % stride == 0:
                        sampled_frames += 1
                        try:
                            raw_detections = self._validate_detections(
                                detector.detect(frame, frame_index / fps)
                            )
                            detector_successes += 1
                        except Exception as exc:
                            detector_errors += 1
                            warnings.add("detector_frame_error")
                            logger.warning("detector_frame_failed", extra={"job_id": str(job.id),
                                                                            "frame_ts_s": frame_index / fps,
                                                                            "error_type": type(exc).__name__})
                            raw_detections = []
                        tracked = tracker.update(raw_detections, frame)
                        for item in tracked:
                            box = item["bbox"]
                            batch.append(Detection(
                                processing_job_id=job.id, video_asset_id=asset.id,
                                label=item["label"], confidence=item["confidence"],
                                bbox_json={
                                    "x": box["x1"], "y": box["y1"],
                                    "w": box["x2"] - box["x1"],
                                    "h": box["y2"] - box["y1"],
                                },
                                frame_ts_s=frame_index / fps,
                                tracker_id=item.get("tracker_id"),
                            ))
                        detections_count += len(tracked)
                        if len(batch) >= 500:
                            self.session.add_all(batch)
                            self.session.commit()
                            batch.clear()
                        if sampled_frames % self.progress_every == 0:
                            self._update_progress(job.id, frame_index, frame_total)
                    frames_processed += 1
                    frame_index += 1
            finally:
                capture.release()

        if sampled_frames == 0:
            raise WorkerFailure("unreadable_video")
        if detector_successes == 0 and detector_errors:
            raise WorkerFailure("detector_error")
        if detector_errors:
            warnings.add("partial_detector_errors")
        if batch:
            self.session.add_all(batch)
            self.session.commit()

        job = self.session.get(ProcessingJob, job_id)
        asset = self.session.get(VideoAsset, asset.id)
        job.status = "completed"
        job.progress_pct = 100
        job.error_code = None
        job.warnings_json = sorted(warnings)
        job.completed_at = datetime.now(timezone.utc)
        asset.status = "ready"
        site = self.session.get(Site, asset.site_id)
        AuditRepository(self.session).record(
            action="processing_job.completed", object_type="processing_job",
            object_id=str(job.id), user_id=job.requested_by_user_id,
            org_id=site.org_id if site else None, ip=None,
            details={"frames_processed": frames_processed, "sampled_frames": sampled_frames,
                     "detection_count": detections_count, "warnings": sorted(warnings),
                     "model_id": job.model_id},
        )
        self._heartbeat(None)
        self.session.commit()

        incidents_created = 0
        if job.requested_by_user_id:
            actor = self.session.get(User, job.requested_by_user_id)
            if actor:
                try:
                    result = RuleEvaluationService(self.session).evaluate_asset(
                        actor, {asset.site_id}, asset.id, processing_job_id=job.id,
                    )
                    incidents_created = sum(int(item["created"]) for item in result)
                except Exception as exc:
                    logger.exception("rule_evaluation_failed", extra={"job_id": str(job_id),
                                                                        "asset_id": str(asset.id),
                                                                        "error_type": type(exc).__name__})
                    self.session.rollback()
                    job = self.session.get(ProcessingJob, job_id)
                    job.warnings_json = sorted(set(job.warnings_json or []) | {"rule_evaluation_failed"})
                    self.session.commit()
            else:
                job.warnings_json = sorted(set(job.warnings_json or []) | {"requester_unavailable"})
                self.session.commit()
        else:
            job.warnings_json = sorted(set(job.warnings_json or []) | {"requester_unavailable"})
            self.session.commit()

        logger.info("processing_job_completed", extra={"job_id": str(job_id), "asset_id": str(asset.id),
                                                         "frames_processed": frames_processed,
                                                         "sampled_frames": sampled_frames,
                                                         "detections": detections_count,
                                                         "model_id": job.model_id,
                                                         "incidents_created": incidents_created,
                                                         "warnings": sorted(warnings),
                                                         "worker_id": self.worker_id})

    def _tracker(self):
        if self.tracker_backend == "none":
            return SimpleIoUTracker()
        elif self.tracker_backend == "bytetrack":
            try:
                return ByteTrackAdapter(frame_rate=self.sample_fps)
            except ImportError as exc:
                raise WorkerFailure("tracker_unavailable") from exc
        raise WorkerFailure("tracker_unavailable")

    def _detector(self, model_id: str = "stub-v1"):
        if model_id == "stub-v1" and self._detector_instance is not None:
            return self._detector_instance
        if model_id in self._detector_instances:
            return self._detector_instances[model_id]
        try:
            spec = self.model_registry.model_spec(model_id)
            if spec.get("format") == "stub":
                detector = StubDetector(self.detector_fixture_path)
            elif spec.get("format") in {"onnx", "pt", "openvino"}:
                detector = YoloDetector(
                    spec["resolved_path"], conf=self.detector_conf,
                    device=self.detector_device, imgsz=self.detector_imgsz,
                )
            else:
                raise WorkerFailure("detector_unavailable")
        except Exception as exc:
            if isinstance(exc, WorkerFailure):
                raise
            raise WorkerFailure("detector_unavailable") from exc
        self._detector_instances[model_id] = detector
        if model_id == "stub-v1":
            self._detector_instance = detector
        return detector

    @staticmethod
    def _validate_detections(values: Any) -> list[dict]:
        if not isinstance(values, (list, tuple)):
            raise ValueError("Detector output must be a sequence")
        result = []
        for item in values:
            label, confidence, bbox = item.get("label"), item.get("confidence"), item.get("bbox")
            if not isinstance(label, str) or not label.strip() or not isinstance(bbox, dict):
                continue
            confidence = float(confidence)
            if not 0 <= confidence <= 1:
                continue
            x1, y1, x2, y2 = (float(bbox[key]) for key in ("x1", "y1", "x2", "y2"))
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                continue
            detection = {
                "label": label[:100],
                "confidence": confidence,
                "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
            }
            tracker_id = item.get("tracker_id")
            if isinstance(tracker_id, str) and tracker_id.strip() and len(tracker_id) <= 100:
                detection["tracker_id"] = tracker_id
            result.append(detection)
        return result

    def _update_progress(self, job_id: UUID, frame_index: int, total_frames: int) -> None:
        job = self.session.get(ProcessingJob, job_id)
        if job is None:
            return
        pct = min(95, int((frame_index / total_frames) * 95)) if total_frames > 0 else min(95, job.progress_pct + 1)
        job.progress_pct = max(job.progress_pct, pct)
        self._heartbeat(job_id)
        self.session.commit()

    def _handle_failure(self, job_id: UUID, error_code: str, *, retryable: bool) -> None:
        self.session.rollback()
        job = self.session.get(ProcessingJob, job_id)
        if job is None:
            return
        asset = self.session.get(VideoAsset, job.video_asset_id)
        retry = retryable and job.attempts < self.max_attempts
        job.status = "queued" if retry else "failed"
        job.error_code = error_code
        job.progress_pct = 0 if retry else job.progress_pct
        job.completed_at = None if retry else datetime.now(timezone.utc)
        if asset:
            asset.status = "queued" if retry else "failed"
        self._heartbeat(None)
        if asset:
            site = self.session.get(Site, asset.site_id)
            AuditRepository(self.session).record(
                action="processing_job.retry_queued" if retry else "processing_job.failed",
                object_type="processing_job", object_id=str(job.id), user_id=job.requested_by_user_id,
                org_id=site.org_id if site else None, ip=None,
                details={"error_code": error_code, "attempt": job.attempts,
                         "max_attempts": self.max_attempts},
            )
        self.session.commit()
        logger.warning("processing_job_retry" if retry else "processing_job_failed_final",
                       extra={"job_id": str(job_id), "error_code": error_code,
                              "attempt": job.attempts, "max_attempts": self.max_attempts,
                              "worker_id": self.worker_id})

    def _heartbeat(self, active_job_id: UUID | None) -> None:
        heartbeat = self.session.get(WorkerHeartbeat, self.worker_id)
        if heartbeat is None:
            heartbeat = WorkerHeartbeat(worker_id=self.worker_id, last_seen=datetime.now(timezone.utc),
                                        active_job_id=active_job_id)
            self.session.add(heartbeat)
        else:
            heartbeat.last_seen = datetime.now(timezone.utc)
            heartbeat.active_job_id = active_job_id


def run_worker_loop(app, worker_number: int, stop: Event) -> None:
    """Run one independent worker session inside its own Flask app context."""
    from ..extensions import db

    with app.app_context():
        worker = VideoJobWorker(
            db.session, app.extensions["evidence_storage"],
            detector_backend=app.config["DETECTOR_BACKEND"],
            detector_model_path=app.config.get("DETECTOR_MODEL_PATH"),
            detector_fixture_path=app.config.get("DETECTOR_FIXTURE_PATH"),
            detector_conf=app.config["DETECTOR_CONF"],
            detector_device=app.config["DETECTOR_DEVICE"],
            detector_imgsz=app.config["DETECTOR_IMGSZ"],
            tracker_backend=app.config["TRACKER_BACKEND"],
            sample_fps=app.config.get("FRAME_SAMPLE_FPS", app.config["WORKER_SAMPLE_FPS"]),
            max_attempts=app.config["WORKER_MAX_ATTEMPTS"],
            progress_every=app.config["WORKER_PROGRESS_EVERY"],
            worker_id=f"{socket.gethostname()}-{os.getpid()}-{worker_number}",
        )
        while not stop.is_set():
            try:
                did_work = worker.run_once()
            except Exception:
                logger.exception("worker_poll_failed", extra={"worker_id": worker.worker_id})
                db.session.rollback()
                did_work = False
            finally:
                db.session.remove()
            if not did_work:
                stop.wait(app.config["WORKER_POLL_SECONDS"])


def run_workers(app, stop: Event | None = None) -> None:
    stop = stop or Event()
    concurrency = app.config["WORKER_CONCURRENCY"]
    if concurrency < 1:
        raise ValueError("WORKER_CONCURRENCY must be at least 1")
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(run_worker_loop, app, number, stop) for number in range(concurrency)]
        for future in futures:
            future.result()
