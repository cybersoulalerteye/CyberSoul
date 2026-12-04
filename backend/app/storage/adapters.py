"""Interface for private evidence storage backends."""

from typing import BinaryIO, Protocol


class ReadableStream(Protocol):
    def read(self, size: int = -1) -> bytes:
        ...


class EvidenceStorage(Protocol):
    def save(self, stream: ReadableStream, *, media_id: str, suffix: str) -> str:
        """Store evidence using an application-generated identifier."""
        ...

    def open(self, storage_key: str) -> BinaryIO:
        """Open evidence after the calling service has authorized access."""
        ...

    def open_thumbnail(self, storage_key: str) -> BinaryIO:
        """Open the private thumbnail associated with an asset storage key."""
        ...

    def save_thumbnail(self, stream: ReadableStream, *, media_id: str) -> str:
        """Save a generated thumbnail in the asset's private directory."""
        ...

    def delete(self, storage_key: str) -> None:
        """Delete an authorized storage object per retention policy."""
        ...

    def list_keys(self) -> list[str]:
        """List stored object keys for integrity and backup operations."""
        ...
