"""Untested NVR/VMS recording adapter contract; this is not live-stream support."""

from collections.abc import Iterator
from datetime import datetime
from typing import BinaryIO, Protocol


class RecordingSourceAdapter(Protocol):
    def get_recording(
        self, source_id: str, start: datetime, end: datetime
    ) -> Iterator[BinaryIO]:
        """Retrieve recorded footage through a verified provider adapter."""
        ...
