"""Interfaces for recorded-frame detection and object tracking backends."""

from collections.abc import Sequence
import json
import logging
import math
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

VEHICLE_NAMES = {
    "vehicle", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
}
PERSON_NAMES = {"person", "pedestrian"}
KNOWN_OTHER_NAMES = {
    "other",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella",
    "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball", "kite",
    "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket", "bottle",
    "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich",
    "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote",
    "keyboard", "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book",
    "clock", "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
}


def normalize_label(label: str) -> str | None:
    """Map known detector names into the stable person/vehicle/other taxonomy."""
    normalized = " ".join(str(label).strip().lower().replace("_", " ").split())
    if normalized in PERSON_NAMES:
        return "person"
    if normalized in VEHICLE_NAMES:
        return "vehicle"
    if normalized in KNOWN_OTHER_NAMES:
        return "other"
    return None


class DetectorAdapter(Protocol):
    def detect(self, frame: Any, frame_ts_s: float = 0.0) -> Sequence[dict[str, Any]]:
        """Return raw detections for a decoded recorded-video frame."""
        ...


class TrackingAdapter(Protocol):
    def update(self, detections: Sequence[dict[str, Any]],
               frame: Any | None = None) -> Sequence[dict[str, Any]]:
        """Associate detections across recorded frames."""
        ...


class StubDetector:
    """Deterministic fixture-backed detector for development and tests."""

    def __init__(self, fixture_path: str | Path | None = None) -> None:
        self._events: dict[float, list[dict[str, Any]]] = {}
        if fixture_path is not None and str(fixture_path).strip():
            path = Path(fixture_path).expanduser()
            try:
                fixture = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError("Stub detector fixture could not be read") from exc
            self._events = self._parse_fixture(fixture)

    @staticmethod
    def _parse_fixture(fixture: Any) -> dict[float, list[dict[str, Any]]]:
        if not isinstance(fixture, list):
            raise ValueError("Stub detector fixture must be a JSON array")
        events: dict[float, list[dict[str, Any]]] = {}
        for item in fixture:
            if not isinstance(item, dict):
                raise ValueError("Stub detector fixture entries must be objects")
            try:
                timestamp = float(item["frame_ts_s"])
                confidence = float(item["confidence"])
                label = normalize_label(item["label"])
                bbox = item["bbox"]
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Stub detector fixture entry is invalid") from exc
            if (not math.isfinite(timestamp) or timestamp < 0
                    or not math.isfinite(confidence) or not 0 <= confidence <= 1):
                raise ValueError("Stub detector fixture timestamp or confidence is invalid")
            if label is None or not isinstance(bbox, dict):
                raise ValueError("Stub detector fixture label or bbox is invalid")
            try:
                if {"x", "y", "w", "h"}.issubset(bbox):
                    x1, y1 = float(bbox["x"]), float(bbox["y"])
                    x2, y2 = x1 + float(bbox["w"]), y1 + float(bbox["h"])
                else:
                    x1, y1, x2, y2 = (
                        float(bbox[key]) for key in ("x1", "y1", "x2", "y2")
                    )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Stub detector fixture bbox is invalid") from exc
            if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
                raise ValueError("Stub detector fixture bbox must be finite")
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise ValueError("Stub detector fixture bbox must be normalized")
            tracker_id = item.get("tracker_id")
            if tracker_id is not None and (
                not isinstance(tracker_id, str) or not tracker_id.strip()
                or len(tracker_id) > 100
            ):
                raise ValueError("Stub detector fixture tracker_id is invalid")
            detection = {
                "label": label,
                "confidence": confidence,
                "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
            }
            if tracker_id is not None:
                detection["tracker_id"] = tracker_id
            events.setdefault(timestamp, []).append(detection)
        return events

    def detect(self, frame: Any, frame_ts_s: float = 0.0) -> Sequence[dict[str, Any]]:
        del frame
        timestamp = float(frame_ts_s)
        if not math.isfinite(timestamp) or timestamp < 0:
            raise ValueError("Frame timestamp must be finite and non-negative")
        matching_timestamp = next(
            (value for value in self._events if math.isclose(timestamp, value, abs_tol=1e-6)),
            None,
        )
        if matching_timestamp is not None:
            return [
                dict(item, bbox=dict(item["bbox"]))
                for item in self._events[matching_timestamp]
            ]
        earlier = [value for value in self._events if value < timestamp]
        later = [value for value in self._events if value > timestamp]
        if not earlier or not later:
            return []
        start, end = max(earlier), min(later)
        left_by_id = {
            (item["tracker_id"], item["label"]): item
            for item in self._events[start] if "tracker_id" in item
        }
        ratio = (timestamp - start) / (end - start)
        interpolated = []
        for right in self._events[end]:
            key = (right.get("tracker_id"), right["label"])
            left = left_by_id.get(key) if key[0] is not None else None
            if left is None:
                continue
            bbox = {
                coordinate: left["bbox"][coordinate]
                + (right["bbox"][coordinate] - left["bbox"][coordinate]) * ratio
                for coordinate in ("x1", "y1", "x2", "y2")
            }
            interpolated.append({
                "label": left["label"],
                "confidence": left["confidence"]
                + (right["confidence"] - left["confidence"]) * ratio,
                "bbox": bbox,
                "tracker_id": key[0],
            })
        return interpolated


class YoloDetector:
    """Ultralytics adapter that returns normalized person/vehicle boxes."""

    def __init__(self, model_path: str, conf: float = 0.25, device: str = "cpu",
                 imgsz: int = 640) -> None:
        if not model_path:
            raise ValueError("DETECTOR_MODEL_PATH is required for the yolo backend")
        model_location = Path(model_path).expanduser()
        if not model_location.exists():
            raise ValueError("Configured detector model path does not exist")
        if not 0 <= conf < 1:
            raise ValueError("Detector confidence threshold must be in [0, 1)")
        if not device.strip():
            raise ValueError("Detector device cannot be blank")
        if imgsz < 32:
            raise ValueError("Detector image size must be at least 32 pixels")
        import numpy as np
        from ultralytics import YOLO

        self.model_path = model_location
        self.conf = conf
        self.device = device.strip()
        self.imgsz = imgsz
        self.model = YOLO(str(model_location))
        # Prediction performs Ultralytics' default letterbox resize to imgsz.
        warmup = np.zeros((imgsz, imgsz, 3), dtype=np.uint8)
        self.model.predict(warmup, conf=conf, device=self.device, imgsz=imgsz, verbose=False)

    def detect(self, frame: Any, frame_ts_s: float = 0.0) -> Sequence[dict[str, Any]]:
        del frame_ts_s
        shape = getattr(frame, "shape", None)
        if (shape is None or len(shape) != 3 or shape[0] <= 0 or shape[1] <= 0
                or shape[2] != 3 or str(getattr(frame, "dtype", "")) != "uint8"):
            raise ValueError("Detector input must be a non-empty uint8 BGR image with three channels")
        height, width = int(shape[0]), int(shape[1])
        result = self.model.predict(frame, conf=self.conf, device=self.device,
                                    imgsz=self.imgsz, verbose=False)[0]
        detections = []
        dropped = 0
        for box in result.boxes:
            x1, y1, x2, y2 = (float(value) for value in box.xyxy[0].tolist())
            class_id = int(box.cls[0].item())
            names = result.names
            class_name = names.get(class_id) if isinstance(names, dict) else names[class_id]
            label = normalize_label(str(class_name))
            if label not in {"person", "vehicle"}:
                dropped += 1
                continue
            detections.append({
                "label": label,
                "confidence": float(box.conf[0].item()),
                "bbox": {"x1": max(0.0, min(1.0, x1 / width)), "y1": max(0.0, min(1.0, y1 / height)),
                         "x2": max(0.0, min(1.0, x2 / width)), "y2": max(0.0, min(1.0, y2 / height))},
            })
        if dropped:
            logger.info("detector_non_target_classes_dropped", extra={"count": dropped})
        return detections


class NoOpTracker:
    """Pass detections through unchanged when tracking is disabled."""

    def update(self, detections: Sequence[dict[str, Any]],
               frame: Any | None = None) -> Sequence[dict[str, Any]]:
        del frame
        return detections


class ByteTrackAdapter:
    """Roboflow ByteTrack adapter with short-lived, per-asset track IDs."""

    def __init__(self, track_thresh: float = 0.5, match_thresh: float = 0.8,
                 frame_rate: float = 30) -> None:
        if not 0 <= track_thresh <= 1 or not 0 <= match_thresh <= 1:
            raise ValueError("ByteTrack thresholds must be in [0, 1]")
        if not math.isfinite(frame_rate) or frame_rate <= 0:
            raise ValueError("ByteTrack frame rate must be positive")
        import numpy as np
        import supervision as sv
        from trackers import ByteTrackTracker

        self._np = np
        self._detections = sv.Detections
        # ByteTrack match_thresh is a cost limit; this API accepts minimum IoU.
        self._tracker = ByteTrackTracker(
            track_activation_threshold=track_thresh,
            minimum_iou_threshold=1 - match_thresh,
            frame_rate=frame_rate,
            minimum_consecutive_frames=1,
        )

    def update(self, detections: Sequence[dict[str, Any]],
               frame: Any | None = None) -> Sequence[dict[str, Any]]:
        del frame
        boxes = []
        confidences = []
        class_ids = []
        for detection in detections:
            label = detection.get("label")
            if label not in {"person", "vehicle", "other"}:
                raise ValueError("ByteTrack received an unsupported detection label")
            bbox = detection.get("bbox")
            if not isinstance(bbox, dict):
                raise ValueError("ByteTrack detection must include a bbox")
            try:
                x1, y1, x2, y2 = (float(bbox[key]) for key in ("x1", "y1", "x2", "y2"))
                confidence = float(detection["confidence"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("ByteTrack detection values are invalid") from exc
            if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
                raise ValueError("ByteTrack bbox must be normalized")
            if not math.isfinite(confidence) or not 0 <= confidence <= 1:
                raise ValueError("ByteTrack confidence must be in [0, 1]")
            boxes.append([x1, y1, x2, y2])
            confidences.append(confidence)
            class_ids.append({"person": 0, "vehicle": 1, "other": 2}[label])

        input_detections = self._detections(
            xyxy=self._np.asarray(boxes, dtype=float).reshape((-1, 4)),
            confidence=self._np.asarray(confidences, dtype=float),
            class_id=self._np.asarray(class_ids, dtype=int),
            data={"source_index": self._np.arange(len(detections), dtype=int)},
        )
        tracked = self._tracker.update(input_detections)
        if len(tracked) == 0:
            return []
        if tracked.tracker_id is None:
            raise RuntimeError("ByteTrack returned detections without track IDs")
        source_indices = tracked.data.get("source_index")
        if source_indices is None or len(source_indices) != len(tracked):
            raise RuntimeError("ByteTrack did not preserve source detection indices")

        output = []
        for source_index, tracker_id, box in zip(
            source_indices, tracked.tracker_id, tracked.xyxy, strict=True
        ):
            index = int(source_index)
            if index < 0 or index >= len(detections):
                raise RuntimeError("ByteTrack returned invalid track metadata")
            if tracker_id is None or int(tracker_id) < 0:
                output.append(dict(detections[index]))
                continue
            x1, y1, x2, y2 = (float(value) for value in box)
            output.append({
                **detections[index],
                "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                "tracker_id": str(int(tracker_id)),
            })
        return output


class SimpleIoUTracker:
    """Small deterministic IoU tracker suitable for the single-worker prototype."""

    def __init__(self, threshold: float = 0.3, max_gap_frames: int = 5) -> None:
        self.threshold = threshold
        self.max_gap_frames = max_gap_frames
        self.frame_index = 0
        self.next_id = 1
        self.tracks: dict[str, tuple[str, dict, int]] = {}

    def update(self, detections: Sequence[dict[str, Any]],
               frame: Any | None = None) -> Sequence[dict[str, Any]]:
        del frame
        self.frame_index += 1
        assigned: set[str] = set()
        output = []
        for detection in detections:
            box = detection.get("bbox", {})
            match, best = None, self.threshold
            for track_id, (label, prior_box, last_seen) in self.tracks.items():
                if track_id in assigned or label != detection.get("label") or self.frame_index - last_seen > self.max_gap_frames:
                    continue
                overlap = _iou(box, prior_box)
                if overlap >= best:
                    match, best = track_id, overlap
            if match is None:
                match = f"track-{self.next_id}"
                self.next_id += 1
            assigned.add(match)
            self.tracks[match] = (str(detection.get("label", "unknown")), box, self.frame_index)
            output.append({**detection, "tracker_id": match})
        self.tracks = {key: value for key, value in self.tracks.items()
                       if self.frame_index - value[2] <= self.max_gap_frames}
        return output


def _iou(left: dict, right: dict) -> float:
    try:
        x1, y1 = max(float(left["x1"]), float(right["x1"])), max(float(left["y1"]), float(right["y1"]))
        x2, y2 = min(float(left["x2"]), float(right["x2"])), min(float(left["y2"]), float(right["y2"]))
        intersection = max(0, x2 - x1) * max(0, y2 - y1)
        area_left = max(0, float(left["x2"]) - float(left["x1"])) * max(0, float(left["y2"]) - float(left["y1"]))
        area_right = max(0, float(right["x2"]) - float(right["x1"])) * max(0, float(right["y2"]) - float(right["y1"]))
        union = area_left + area_right - intersection
        return intersection / union if union else 0
    except (KeyError, TypeError, ValueError):
        return 0
