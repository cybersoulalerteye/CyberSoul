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
