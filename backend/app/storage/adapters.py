"""Interface for private evidence storage backends."""

from typing import BinaryIO, Protocol


class EvidenceStorage(Protocol):
    def save(self, stream: BinaryIO, *, media_id: str, suffix: str) -> str:
        """Store evidence using an application-generated identifier."""
        ...

    def open(self, storage_key: str) -> BinaryIO:
        """Open evidence after the calling service has authorized access."""
        ...

    def delete(self, storage_key: str) -> None:
        """Delete an authorized storage object per retention policy."""
        ...
