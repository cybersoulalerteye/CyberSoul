"""Unit checks for the YOLO adapter contract and stable label mapping."""

import json
import logging
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from app.detection.adapters import (
    ByteTrackAdapter,
    NoOpTracker,
    SimpleIoUTracker,
    StubDetector,
    YoloDetector,
    normalize_label,
)
from app.workers.video import VideoJobWorker


class _TensorValue:
    def __init__(self, value):
        self.value = value

    def item(self):
        return self.value


class _Box:
    def __init__(self, xyxy, class_id, confidence):
        self.xyxy = [SimpleNamespace(tolist=lambda: xyxy)]
        self.cls = [_TensorValue(class_id)]
        self.conf = [_TensorValue(confidence)]


class _FakeYolo:
    instance = None

    def __init__(self, model_path):
        self.model_path = model_path
        self.calls = []
        _FakeYolo.instance = self

    def predict(self, frame, **kwargs):
        self.calls.append((frame, kwargs))
        boxes = [
            _Box([10, 20, 110, 80], 0, 0.9),
            _Box([120, 10, 190, 90], 1, 0.8),
            _Box([1, 1, 20, 20], 2, 0.7),
            _Box([0, 0, 30, 30], 3, 0.6),
        ]
        return [SimpleNamespace(boxes=boxes,
                                names={0: "person", 1: "car", 2: "chair", 3: "unlisted_class"})]


class _FakeSupervisionDetections:
    def __init__(self, *, xyxy, confidence, class_id, data):
        self.xyxy = xyxy
        self.confidence = confidence
        self.class_id = class_id
        self.data = data
        self.tracker_id = None

    def __len__(self):
        return len(self.xyxy)


class _FakeByteTrackTracker:
    instance = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        _FakeByteTrackTracker.instance = self

    def update(self, detections):
        detections.tracker_id = np.where(detections.confidence >= 0.5, 17, -1)
        return detections


@pytest.mark.parametrize(("input_label", "expected"), [
    ("Person", "person"), ("pedestrian", "person"), ("car", "vehicle"),
    ("motorcycle", "vehicle"), ("chair", "other"), ("other", "other"),
    ("unlisted_class", None),
])
def test_normalize_label(input_label, expected):
    assert normalize_label(input_label) == expected


def test_yolo_adapter_matches_stub_contract_and_warms_up(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="app.detection.adapters")
    model_file = tmp_path / "detector.onnx"
    model_file.write_bytes(b"test model placeholder")
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=_FakeYolo))

    detector = YoloDetector(str(model_file), conf=0.35, device="cpu", imgsz=320)
    frame = np.zeros((100, 200, 3), dtype=np.uint8)
    detections = detector.detect(frame)
    fixture_path = tmp_path / "events.json"
    fixture_path.write_text(json.dumps([{
        "frame_ts_s": 0.0, "label": "person", "confidence": 0.91,
        "bbox": {"x": 0.1, "y": 0.2, "w": 0.4, "h": 0.6},
    }]), encoding="utf-8")
    stub_result = StubDetector(fixture_path).detect(frame)

    assert len(_FakeYolo.instance.calls) == 2  # warm-up and the requested frame
    assert _FakeYolo.instance.calls[0][1] == {
        "conf": 0.35, "device": "cpu", "imgsz": 320, "verbose": False,
    }
    assert {"label", "confidence", "bbox"} == set(stub_result[0]) == set(detections[0])
    assert [item["label"] for item in detections] == ["person", "vehicle"]
    assert detections[0]["bbox"] == {"x1": 0.05, "y1": 0.2, "x2": 0.55, "y2": 0.8}
    assert all(0 <= coordinate <= 1 for item in detections
               for coordinate in item["bbox"].values())
    dropped_log = next(
        record for record in caplog.records
        if record.message == "detector_non_target_classes_dropped"
    )
    assert dropped_log.count == 2


def test_yolo_adapter_returns_structured_detections_for_short_clip(tmp_path, monkeypatch):
    model_file = tmp_path / "detector.onnx"
    model_file.write_bytes(b"test model placeholder")
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=_FakeYolo))
    clip_path = tmp_path / "short-clip.mp4"
    writer = cv2.VideoWriter(
        str(clip_path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (64, 48)
    )
    assert writer.isOpened()
    try:
        for index in range(3):
            writer.write(np.full((48, 64, 3), index * 20, dtype=np.uint8))
    finally:
        writer.release()

    detector = YoloDetector(str(model_file), conf=0.35, device="cpu", imgsz=64)
    capture = cv2.VideoCapture(str(clip_path))
    frame_detections = []
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            frame_detections.append(detector.detect(frame, len(frame_detections) / 5.0))
    finally:
        capture.release()

    assert len(frame_detections) == 3
    assert all([item["label"] for item in detections] == ["person", "vehicle"]
               for detections in frame_detections)
    assert all({"label", "confidence", "bbox"} == set(item)
               for detections in frame_detections for item in detections)


def test_stub_detector_looks_up_and_interpolates_fixture_events(tmp_path):
    fixture_path = tmp_path / "events.json"
    fixture_path.write_text(json.dumps([
        {
            "frame_ts_s": 1.0,
            "label": "person",
            "confidence": 0.8,
            "bbox": {"x": 0.2, "y": 0.1, "w": 0.2, "h": 0.6},
            "tracker_id": "t1",
        },
        {
            "frame_ts_s": 3.0,
            "label": "person",
            "confidence": 1.0,
            "bbox": {"x": 0.4, "y": 0.3, "w": 0.2, "h": 0.6},
            "tracker_id": "t1",
        },
    ]), encoding="utf-8")
    detector = StubDetector(fixture_path)

    looked_up = detector.detect(None, 1.0)
    interpolated = detector.detect(None, 2.0)

    assert looked_up[0]["bbox"] == {"x1": 0.2, "y1": 0.1, "x2": 0.4, "y2": 0.7}
    assert looked_up[0]["tracker_id"] == "t1"
    assert interpolated[0]["label"] == "person"
    assert interpolated[0]["confidence"] == pytest.approx(0.9)
    assert list(interpolated[0]["bbox"].values()) == pytest.approx(
        [0.3, 0.2, 0.5, 0.8]
    )
    assert interpolated[0]["tracker_id"] == "t1"
    assert detector.detect(None, 2.0) == interpolated
    looked_up[0]["bbox"]["x1"] = 0.9
    assert detector.detect(None, 1.0)[0]["bbox"]["x1"] == 0.2


def test_stub_detector_returns_empty_without_a_matching_fixture_event(tmp_path):
    empty_fixture = tmp_path / "empty.json"
    empty_fixture.write_text("[]", encoding="utf-8")

    assert StubDetector().detect(None) == []
    assert StubDetector(empty_fixture).detect(None, 0) == []


def test_stub_detector_rejects_invalid_fixture(tmp_path):
    fixture_path = tmp_path / "invalid.json"
    fixture_path.write_text('{"events": []}', encoding="utf-8")

    with pytest.raises(ValueError, match="JSON array"):
        StubDetector(fixture_path)


def test_yolo_adapter_rejects_invalid_frame_before_inference(tmp_path, monkeypatch):
    model_file = tmp_path / "detector.pt"
    model_file.touch()
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=_FakeYolo))
    detector = YoloDetector(str(model_file))

    with pytest.raises(ValueError, match="uint8 BGR"):
        detector.detect(np.zeros((10, 10), dtype=np.uint8))
    assert len(_FakeYolo.instance.calls) == 1  # warm-up only


def test_noop_tracker_preserves_detector_contract():
    detections = [{"label": "person", "confidence": 0.9,
                   "bbox": {"x1": 0.1, "y1": 0.1, "x2": 0.2, "y2": 0.8}}]

    assert NoOpTracker().update(detections, np.zeros((10, 10, 3), dtype=np.uint8)) == detections


def test_bytetrack_adapter_assigns_stable_ids_and_maps_thresholds(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "supervision", SimpleNamespace(Detections=_FakeSupervisionDetections)
    )
    monkeypatch.setitem(
        sys.modules, "trackers", SimpleNamespace(ByteTrackTracker=_FakeByteTrackTracker)
    )
    tracker = ByteTrackAdapter(track_thresh=0.5, match_thresh=0.8)
    detection = {
        "label": "person",
        "confidence": 0.9,
        "bbox": {"x1": 0.1, "y1": 0.2, "x2": 0.3, "y2": 0.4},
    }

    first = tracker.update([detection])
    second = tracker.update([detection])

    assert _FakeByteTrackTracker.instance.kwargs == {
        "track_activation_threshold": 0.5,
        "minimum_iou_threshold": pytest.approx(0.2),
        "frame_rate": 30,
        "minimum_consecutive_frames": 1,
    }
    assert first[0]["tracker_id"] == second[0]["tracker_id"] == "17"
    assert first[0]["bbox"] == detection["bbox"]


def test_bytetrack_adapter_leaves_untracked_detections_without_an_id(monkeypatch):
    monkeypatch.setitem(
        sys.modules, "supervision", SimpleNamespace(Detections=_FakeSupervisionDetections)
    )
    monkeypatch.setitem(
        sys.modules, "trackers", SimpleNamespace(ByteTrackTracker=_FakeByteTrackTracker)
    )
    tracker = ByteTrackAdapter()
    detection = {
        "label": "person",
        "confidence": 0.2,
        "bbox": {"x1": 0.1, "y1": 0.2, "x2": 0.3, "y2": 0.4},
    }

    result = tracker.update([detection])

    assert result == [detection]


def test_simple_iou_tracker_fallback_preserves_ids_for_overlapping_boxes():
    tracker = SimpleIoUTracker()
    detection = {
        "label": "person",
        "confidence": 0.9,
        "bbox": {"x1": 0.1, "y1": 0.1, "x2": 0.3, "y2": 0.3},
    }
    next_frame = {
        **detection,
        "bbox": {"x1": 0.11, "y1": 0.1, "x2": 0.31, "y2": 0.3},
    }

    first = tracker.update([detection])
    second = tracker.update([next_frame])

    assert first[0]["tracker_id"] == second[0]["tracker_id"]


def test_none_tracker_backend_creates_a_fresh_iou_tracker_per_asset():
    worker = VideoJobWorker.__new__(VideoJobWorker)
    worker.tracker_backend = "none"

    first = worker._tracker()
    second = worker._tracker()

    assert isinstance(first, SimpleIoUTracker)
    assert isinstance(second, SimpleIoUTracker)
    assert first is not second
