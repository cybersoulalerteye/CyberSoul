"""Tests for ML README 05: frame sampling, adapter preprocessing, timestamps, and memory."""

from datetime import datetime, timedelta, timezone
import gc
from io import BytesIO
import math
from pathlib import Path
import sys
import tempfile
import tracemalloc
from types import SimpleNamespace
from uuid import uuid4
import weakref

import cv2
import numpy as np
import pytest

from app import create_app
from app.detection.adapters import (
    PreprocessedFrame,
    YoloDetector,
    denormalize_bbox,
    preprocess_yolo_frame,
    unletterbox_bbox,
)
from app.extensions import db
from app.models import Detection, Organisation, ProcessingJob, Site, User, VideoAsset
from app.workers.video import VideoJobWorker


def _write_sample_mp4(
    path: Path,
    *,
    width: int,
    height: int,
    fps: float,
    frame_count: int,
    bgr_color: tuple[int, int, int] = (20, 100, 220),
) -> Path:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (width, height),
    )
    assert writer.isOpened()
    frame = np.full((height, width, 3), bgr_color, dtype=np.uint8)
    try:
        for _ in range(frame_count):
            writer.write(frame)
    finally:
        writer.release()
    return path


@pytest.fixture
def worker_app(tmp_path: Path):
    app = create_app(
        {
            "FLASK_ENV": "test",
            "TESTING": True,
            "SECRET_KEY": "test-only-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "MEDIA_ROOT": str(tmp_path / "media"),
        }
    )
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _queue_video_job(app, video_path: Path) -> tuple[ProcessingJob, VideoAsset]:
    organisation = Organisation(name=f"Sampling Org {uuid4()}")
    db.session.add(organisation)
    db.session.flush()
    site = Site(org_id=organisation.id, name="Site A", timezone="UTC")
    user = User(
        org_id=organisation.id,
        email=f"operator-{uuid4()}@example.test",
        password_hash="test-hash",
        role="operator",
        is_active=True,
    )
    db.session.add_all([site, user])
    db.session.flush()

    asset_id = uuid4()
    storage = app.extensions["evidence_storage"]
    video_bytes = video_path.read_bytes()
    storage_key = storage.save(BytesIO(video_bytes), media_id=f"{organisation.id}/{asset_id}", suffix="mp4")
    asset = VideoAsset(
        id=asset_id,
        site_id=site.id,
        filename=f"{asset_id}.mp4",
        storage_key=storage_key,
        original_name=video_path.name,
        size_bytes=len(video_bytes),
        status="queued",
    )
    db.session.add(asset)
    db.session.flush()
    job = ProcessingJob(video_asset_id=asset.id, requested_by_user_id=user.id)
    db.session.add(job)
    db.session.commit()
    return job, asset


def test_frame_sample_fps_is_configurable_via_env_without_code_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FRAME_SAMPLE_FPS", raising=False)
    monkeypatch.delenv("WORKER_SAMPLE_FPS", raising=False)
    default_app = create_app({"FLASK_ENV": "test", "TESTING": True, "SECRET_KEY": "test-secret"})
    assert default_app.config["WORKER_SAMPLE_FPS"] == 2.0
    assert default_app.config["FRAME_SAMPLE_FPS"] == 2.0

    monkeypatch.setenv("FRAME_SAMPLE_FPS", "5")
    configured_app = create_app({"FLASK_ENV": "test", "TESTING": True, "SECRET_KEY": "test-secret"})
    assert configured_app.config["WORKER_SAMPLE_FPS"] == 5.0
    assert configured_app.config["FRAME_SAMPLE_FPS"] == 5.0

    monkeypatch.setenv("FRAME_SAMPLE_FPS", "0")
    with pytest.raises(RuntimeError, match="sample rate"):
        create_app({"FLASK_ENV": "test", "TESTING": True, "SECRET_KEY": "test-secret"})

    monkeypatch.setenv("FRAME_SAMPLE_FPS", "not-a-number")
    with pytest.raises(RuntimeError, match="FRAME_SAMPLE_FPS"):
        create_app({"FLASK_ENV": "test", "TESTING": True, "SECRET_KEY": "test-secret"})


def test_worker_respects_configured_sampling_rate_on_sample_video(
    worker_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_path = _write_sample_mp4(
        tmp_path / "sample-10fps.mp4",
        width=160,
        height=90,
        fps=10.0,
        frame_count=20,
    )

    class _CountingDetector:
        def __init__(self) -> None:
            self.timestamps: list[float] = []

        def detect(self, frame, frame_ts_s: float = 0.0):
            self.timestamps.append(frame_ts_s)
            return []

    with worker_app.app_context():
        _job_default, _ = _queue_video_job(worker_app, video_path)
        detector_2fps = _CountingDetector()
        worker_2fps = VideoJobWorker(
            db.session,
            worker_app.extensions["evidence_storage"],
            sample_fps=worker_app.config["FRAME_SAMPLE_FPS"],
            worker_id="worker-2fps",
        )
        worker_2fps._detector_instance = detector_2fps
        assert worker_2fps.run_once()
        # 10 FPS video sampled at 2 FPS => stride 5 => frames 0, 5, 10, 15.
        assert detector_2fps.timestamps == pytest.approx([0.0, 0.5, 1.0, 1.5])

    monkeypatch.setenv("FRAME_SAMPLE_FPS", "5")
    reconfigured_app = create_app(
        {
            "FLASK_ENV": "test",
            "TESTING": True,
            "SECRET_KEY": "test-only-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "MEDIA_ROOT": str(tmp_path / "media-5fps"),
        }
    )
    with reconfigured_app.app_context():
        db.create_all()
        _queue_video_job(reconfigured_app, video_path)
        detector_5fps = _CountingDetector()
        worker_5fps = VideoJobWorker(
            db.session,
            reconfigured_app.extensions["evidence_storage"],
            sample_fps=reconfigured_app.config["FRAME_SAMPLE_FPS"],
            worker_id="worker-5fps",
        )
        worker_5fps._detector_instance = detector_5fps
        assert worker_5fps.run_once()
        # 10 FPS video sampled at 5 FPS => stride 2 => 10 sampled frames.
        assert detector_5fps.timestamps == pytest.approx([i * 0.2 for i in range(10)])
        db.session.remove()
        db.drop_all()


def test_adapter_preprocessing_on_sample_video_dimensions_and_color_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    landscape_path = _write_sample_mp4(
        tmp_path / "landscape.mp4",
        width=320,
        height=180,
        fps=10.0,
        frame_count=5,
        bgr_color=(20, 100, 220),
    )

    capture = cv2.VideoCapture(str(landscape_path))
    try:
        assert capture.isOpened()
        ok, frame = capture.read()
        assert ok
    finally:
        capture.release()

    preprocessed = preprocess_yolo_frame(frame, target_size=640)
    assert isinstance(preprocessed, PreprocessedFrame)
    assert preprocessed.original_width == 320
    assert preprocessed.original_height == 180
    assert preprocessed.original_dimensions == (180, 320)
    assert preprocessed.image.shape == (640, 640, 3)
    assert preprocessed.image.dtype == np.float32
    assert float(preprocessed.image.min()) >= 0.0
    assert float(preprocessed.image.max()) <= 1.0

    # Aspect ratio 320:180 = 16:9 preserved inside 640x640 => 640x360 with 140px top/bottom bars.
    assert preprocessed.resized_width == 640
    assert preprocessed.resized_height == 360
    assert preprocessed.pad_left == 0
    assert preprocessed.pad_right == 0
    assert preprocessed.pad_top == 140
    assert preprocessed.pad_bottom == 140

    # Top and bottom letterbox padding uses constant 114/255 gray.
    assert np.allclose(preprocessed.image[10, 100], 114.0 / 255.0, atol=1e-5)
    assert np.allclose(preprocessed.image[620, 500], 114.0 / 255.0, atol=1e-5)

    # Colour order converted BGR (20, 100, 220) -> RGB (~220/255, ~100/255, ~20/255).
    raw_bgr_center = frame[90, 160]
    rgb_center = preprocessed.image[320, 320]
    assert raw_bgr_center[0] < raw_bgr_center[1] < raw_bgr_center[2]
    assert rgb_center[0] > rgb_center[1] > rgb_center[2]
    assert np.allclose(rgb_center, raw_bgr_center[::-1].astype(np.float32) / 255.0, atol=1e-2)

    # Bbox unletterboxing and denormalisation back to original 320x180 coordinates.
    norm_box = unletterbox_bbox([160.0, 230.0, 320.0, 410.0], preprocessed)
    assert norm_box == pytest.approx({"x1": 0.25, "y1": 0.25, "x2": 0.5, "y2": 0.75})
    pixel_box = denormalize_bbox(
        norm_box, preprocessed.original_width, preprocessed.original_height
    )
    assert pixel_box == pytest.approx({"x1": 80.0, "y1": 45.0, "x2": 160.0, "y2": 135.0})

    # Portrait video preserves aspect ratio with left/right letterbox padding.
    portrait_path = _write_sample_mp4(
        tmp_path / "portrait.mp4",
        width=180,
        height=320,
        fps=10.0,
        frame_count=2,
    )
    cap_portrait = cv2.VideoCapture(str(portrait_path))
    try:
        ok, portrait_frame = cap_portrait.read()
        assert ok
    finally:
        cap_portrait.release()
    portrait_prep = preprocess_yolo_frame(portrait_frame, target_size=640)
    assert portrait_prep.original_dimensions == (320, 180)
    assert portrait_prep.resized_width == 360
    assert portrait_prep.resized_height == 640
    assert portrait_prep.pad_left == 140
    assert portrait_prep.pad_right == 140
    assert portrait_prep.pad_top == 0
    assert portrait_prep.pad_bottom == 0

    # YoloDetector exposes adapter preprocessing using configured imgsz.
    model_file = tmp_path / "model.onnx"
    model_file.write_bytes(b"placeholder")

    class _NoopYolo:
        def __init__(self, _path):
            pass

        def predict(self, _frame, **_kwargs):
            return [SimpleNamespace(boxes=[], names={0: "person"})]

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=_NoopYolo))
    detector = YoloDetector(str(model_file), imgsz=640)
    adapter_prep = detector.preprocess(frame)
    assert adapter_prep.image.shape == (640, 640, 3)
    assert adapter_prep.original_dimensions == (180, 320)


def test_frame_ts_s_uses_source_fps_not_wall_clock_time(
    worker_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 20 FPS, 40 frames => 2.0s recorded footage; sampled at 2 FPS => 0.0, 0.5, 1.0, 1.5.
    video_path = _write_sample_mp4(
        tmp_path / "source-20fps.mp4",
        width=160,
        height=120,
        fps=20.0,
        frame_count=40,
    )

    class _WallClockPoisonedDetector:
        def __init__(self) -> None:
            self.received_ts: list[float] = []

        def detect(self, frame, frame_ts_s: float = 0.0):
            del frame
            self.received_ts.append(frame_ts_s)
            return [{
                "label": "person",
                "confidence": 0.9,
                "bbox": {"x1": 0.1, "y1": 0.1, "x2": 0.3, "y2": 0.8},
                "tracker_id": "t-1",
            }]

    # Simulate wall-clock jumping far ahead between frames; frame_ts_s must ignore it.
    fake_now = [datetime(2020, 1, 1, tzinfo=timezone.utc)]

    class _FakeDateTime:
        @classmethod
        def now(cls, tz=None):
            fake_now[0] = fake_now[0] + timedelta(hours=1)
            return fake_now[0] if tz is None else fake_now[0].astimezone(tz)

    monkeypatch.setattr("app.workers.video.datetime", _FakeDateTime)

    with worker_app.app_context():
        job, asset = _queue_video_job(worker_app, video_path)
        detector = _WallClockPoisonedDetector()
        worker = VideoJobWorker(
            db.session,
            worker_app.extensions["evidence_storage"],
            sample_fps=2.0,
            worker_id="worker-ts-check",
        )
        worker._detector_instance = detector
        assert worker.run_once()

        expected_timestamps = [0.0, 0.5, 1.0, 1.5]
        assert detector.received_ts == pytest.approx(expected_timestamps)

        persisted = [
            float(row.frame_ts_s)
            for row in db.session.query(Detection)
            .filter_by(processing_job_id=job.id, video_asset_id=asset.id)
            .order_by(Detection.frame_ts_s)
            .all()
        ]
        assert persisted == pytest.approx(expected_timestamps)


def test_worker_handles_nan_source_fps_gracefully(
    worker_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_path = _write_sample_mp4(
        tmp_path / "dummy.mp4", width=64, height=64, fps=10.0, frame_count=3,
    )

    class _NanFpsCapture:
        def __init__(self, _path):
            self._idx = 0

        def isOpened(self):
            return True

        def get(self, prop_id):
            if prop_id == cv2.CAP_PROP_FPS:
                return math.nan
            if prop_id == cv2.CAP_PROP_FRAME_COUNT:
                return 3
            return 0.0

        def read(self):
            if self._idx >= 3:
                return False, None
            self._idx += 1
            return True, np.zeros((64, 64, 3), dtype=np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(cv2, "VideoCapture", _NanFpsCapture)
    with worker_app.app_context():
        job, _ = _queue_video_job(worker_app, video_path)
        worker = VideoJobWorker(
            db.session,
            worker_app.extensions["evidence_storage"],
            sample_fps=2.0,
            worker_id="worker-nan-fps",
        )
        assert worker.run_once()
        db.session.refresh(job)
        assert job.status == "completed"
        assert "source_fps_unavailable" in (job.warnings_json or [])


def test_worker_processes_frames_sequentially_without_memory_accumulation_or_frame_disk_writes(
    worker_app, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    video_path = _write_sample_mp4(
        tmp_path / "placeholder.mp4", width=64, height=64, fps=10.0, frame_count=2,
    )

    class _WeakRefableFrame(np.ndarray):
        pass

    total_frames = 60
    height, width = 720, 1280  # ~2.76 MB per frame (~165 MB if all frames accumulated)
    frame_refs: list[weakref.ref] = []

    class _LargeSequentialCapture:
        def __init__(self, _path):
            self._index = 0

        def isOpened(self):
            return True

        def get(self, prop_id):
            if prop_id == cv2.CAP_PROP_FPS:
                return 2.0
            if prop_id == cv2.CAP_PROP_FRAME_COUNT:
                return total_frames
            return 0.0

        def read(self):
            if self._index >= total_frames:
                return False, None
            self._index += 1
            arr = np.zeros((height, width, 3), dtype=np.uint8).view(_WeakRefableFrame)
            frame_refs.append(weakref.ref(arr))
            return True, arr

        def release(self):
            pass

    live_during_detect: list[int] = []

    class _InspectingDetector:
        def detect(self, frame, frame_ts_s: float = 0.0):
            del frame, frame_ts_s
            gc.collect()
            live_during_detect.append(sum(1 for ref in frame_refs if ref() is not None))
            return []

    monkeypatch.setattr(cv2, "VideoCapture", _LargeSequentialCapture)

    # Track temporary directories created by the worker to verify cleanup and no image writes.
    created_temp_dirs: list[Path] = []
    real_tempdir = tempfile.TemporaryDirectory

    class _TrackingTempDir:
        def __init__(self, *args, **kwargs):
            self._inner = real_tempdir(*args, **kwargs)
            created_temp_dirs.append(Path(self._inner.name))

        def __enter__(self):
            return self._inner.__enter__()

        def __exit__(self, exc_type, exc_val, exc_tb):
            # Confirm no extracted frame images were written inside temp dir before cleanup.
            temp_path = Path(self._inner.name)
            image_files = [
                p for p in temp_path.rglob("*")
                if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
            ]
            assert image_files == []
            return self._inner.__exit__(exc_type, exc_val, exc_tb)

    monkeypatch.setattr("app.workers.video.tempfile.TemporaryDirectory", _TrackingTempDir)

    with worker_app.app_context():
        _queue_video_job(worker_app, video_path)
        worker = VideoJobWorker(
            db.session,
            worker_app.extensions["evidence_storage"],
            sample_fps=2.0,
            worker_id="worker-memory-check",
        )
        worker._detector_instance = _InspectingDetector()

        tracemalloc.start()
        try:
            assert worker.run_once()
            _current, peak_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

    gc.collect()
    assert len(frame_refs) == total_frames
    # At most 1 frame should ever be live during detection (sequential processing).
    assert max(live_during_detect) <= 1
    # After processing finishes, zero decoded frames remain retained in memory.
    assert sum(1 for ref in frame_refs if ref() is not None) == 0
    # Peak Python memory stayed far below 165 MB (all 60 frames combined).
    assert peak_bytes < 30 * 1024 * 1024

    # No frame images written in MEDIA_ROOT and temp directory was removed.
    media_root = Path(worker_app.config["MEDIA_ROOT"])
    media_images = [
        p for p in media_root.rglob("*")
        if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
    ]
    assert media_images == []
    assert all(not d.exists() for d in created_temp_dirs)
