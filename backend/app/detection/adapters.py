"""Interfaces for recorded-frame detection and object tracking backends."""

from collections.abc import Sequence
from typing import Any, Protocol


class DetectorAdapter(Protocol):
    def detect(self, frame: Any) -> Sequence[dict[str, Any]]:
        """Return raw detections for a decoded recorded-video frame."""
        ...


class TrackingAdapter(Protocol):
    def update(self, detections: Sequence[dict[str, Any]]) -> Sequence[dict[str, Any]]:
        """Associate detections across recorded frames."""
        ...


class StubDetector:
    """Deterministic development detector; emits one normalized person box per frame."""

    def detect(self, frame: Any) -> Sequence[dict[str, Any]]:
        del frame
        return [{"label": "person", "confidence": 0.99,
                 "bbox": {"x1": 0.45, "y1": 0.35, "x2": 0.55, "y2": 0.85}}]


class YoloDetector:
    """Ultralytics adapter returning normalized boxes and raw detector confidence."""

    def __init__(self, model_path: str) -> None:
        if not model_path:
            raise ValueError("DETECTOR_MODEL_PATH is required for the yolo backend")
        from ultralytics import YOLO

        self.model = YOLO(model_path)

    def detect(self, frame: Any) -> Sequence[dict[str, Any]]:
        height, width = frame.shape[:2]
        result = self.model.predict(frame, verbose=False)[0]
        detections = []
        for box in result.boxes:
            x1, y1, x2, y2 = (float(value) for value in box.xyxy[0].tolist())
            class_id = int(box.cls[0].item())
            names = result.names
            detections.append({
                "label": str(names[class_id]),
                "confidence": float(box.conf[0].item()),
                "bbox": {"x1": max(0, min(1, x1 / width)), "y1": max(0, min(1, y1 / height)),
                         "x2": max(0, min(1, x2 / width)), "y2": max(0, min(1, y2 / height))},
            })
        return detections


class SimpleIoUTracker:
    """Small deterministic IoU tracker suitable for the single-worker prototype."""

    def __init__(self, threshold: float = 0.3, max_gap_frames: int = 5) -> None:
        self.threshold = threshold
        self.max_gap_frames = max_gap_frames
        self.frame_index = 0
        self.next_id = 1
        self.tracks: dict[str, tuple[str, dict, int]] = {}

    def update(self, detections: Sequence[dict[str, Any]]) -> Sequence[dict[str, Any]]:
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
