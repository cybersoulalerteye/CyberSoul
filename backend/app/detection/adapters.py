"""Interfaces for recorded-frame detection and object tracking backends."""

from collections.abc import Sequence
import logging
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
    def detect(self, frame: Any) -> Sequence[dict[str, Any]]:
        """Return raw detections for a decoded recorded-video frame."""
        ...


class TrackingAdapter(Protocol):
    def update(self, detections: Sequence[dict[str, Any]],
               frame: Any | None = None) -> Sequence[dict[str, Any]]:
        """Associate detections across recorded frames."""
        ...


class StubDetector:
    """Deterministic development detector; emits one normalized person box per frame."""

    def detect(self, frame: Any) -> Sequence[dict[str, Any]]:
        del frame
        return [{"label": "person", "confidence": 0.99,
                 "bbox": {"x1": 0.45, "y1": 0.35, "x2": 0.55, "y2": 0.85}}]


class YoloDetector:
    """Ultralytics adapter with a stable label set and normalized boxes."""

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

    def detect(self, frame: Any) -> Sequence[dict[str, Any]]:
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
            if label is None:
                dropped += 1
                continue
            detections.append({
                "label": label,
                "confidence": float(box.conf[0].item()),
                "bbox": {"x1": max(0.0, min(1.0, x1 / width)), "y1": max(0.0, min(1.0, y1 / height)),
                         "x2": max(0.0, min(1.0, x2 / width)), "y2": max(0.0, min(1.0, y2 / height))},
            })
        if dropped:
            logger.info("detector_unknown_classes_dropped", extra={"count": dropped})
        return detections


class NoOpTracker:
    """Pass detections through unchanged when tracking is disabled."""

    def update(self, detections: Sequence[dict[str, Any]],
               frame: Any | None = None) -> Sequence[dict[str, Any]]:
        del frame
        return detections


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
