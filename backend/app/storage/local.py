"""Private local filesystem storage for recorded media and thumbnails."""

import os
import re
import tempfile
from os import walk
from pathlib import Path, PurePosixPath
from typing import BinaryIO
from uuid import UUID

from .adapters import ReadableStream


class LocalEvidenceStorage:
    def __init__(self, media_root: str | Path) -> None:
        self.root = Path(media_root).expanduser().resolve()

    def save(self, stream: ReadableStream, *, media_id: str, suffix: str) -> str:
        org_id, asset_id = self._media_ids(media_id)
        suffix = suffix.lower().lstrip(".")
        if suffix not in {"mp4", "mov", "webm"}:
            raise ValueError("Unsupported media extension")
        key = f"{org_id}/{asset_id}/original.{suffix}"
        return self._write(stream, key)

    def save_thumbnail(self, stream: ReadableStream, *, media_id: str) -> str:
        org_id, asset_id = self._media_ids(media_id)
        return self._write(stream, f"{org_id}/{asset_id}/thumbnail.jpg")

    def _write(self, stream: ReadableStream, key: str) -> str:
        destination = self._path(key)
        directory = destination.parent
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        current = self.root
        for part in directory.relative_to(self.root).parts:
            current = current / part
            current.mkdir(exist_ok=True, mode=0o700)
            try:
                os.chmod(current, 0o700)
            except OSError:
                pass
        directory = directory.resolve()
        if not directory.is_relative_to(self.root):
            raise ValueError("Media path is outside the storage root")

        descriptor, temporary_name = tempfile.mkstemp(prefix=".upload-", dir=directory)
        temporary_path = Path(temporary_name)
        try:
            try:
                os.chmod(temporary_path, 0o600)
            except OSError:
                pass
            with os.fdopen(descriptor, "wb") as target:
                while block := stream.read(1024 * 1024):
                    target.write(block)
                target.flush()
                os.fsync(target.fileno())
            if destination.exists() or destination.is_symlink():
                raise FileExistsError("Generated media key already exists")
            os.replace(temporary_path, destination)
        except Exception:
            try:
                os.close(descriptor)
            except OSError:
                pass
            temporary_path.unlink(missing_ok=True)
            raise
        return key

    def open(self, storage_key: str) -> BinaryIO:
        return self._path(storage_key).open("rb")

    def open_thumbnail(self, storage_key: str) -> BinaryIO:
        path = self._path(storage_key)
        thumbnail_key = f"{path.parent.relative_to(self.root).as_posix()}/thumbnail.jpg"
        return self._path(thumbnail_key).open("rb")

    def delete(self, storage_key: str) -> None:
        self._path(storage_key).unlink(missing_ok=True)

    def list_keys(self) -> list[str]:
        if not self.root.exists():
            return []
        keys = []
        for directory, subdirectories, filenames in walk(self.root, followlinks=False):
            base = Path(directory)
            subdirectories[:] = [
                name for name in subdirectories
                if not (base / name).is_symlink()
            ]
            for filename in filenames:
                path = base / filename
                if path.is_symlink() or not path.is_file():
                    continue
                keys.append(path.relative_to(self.root).as_posix())
        return sorted(keys)

    @staticmethod
    def _media_ids(media_id: str) -> tuple[str, str]:
        pieces = media_id.split("/")
        if len(pieces) != 2:
            raise ValueError("Invalid generated media identifier")
        try:
            return str(UUID(pieces[0])), str(UUID(pieces[1]))
        except ValueError as exc:
            raise ValueError("Invalid generated media identifier") from exc

    def _path(self, storage_key: str) -> Path:
        if "\x00" in storage_key or "\\" in storage_key or re.match(r"^[A-Za-z]:", storage_key):
            raise ValueError("Invalid storage key")
        parts = PurePosixPath(storage_key).parts
        if len(parts) != 3 or any(part in {"", ".", ".."} for part in parts):
            raise ValueError("Invalid storage key")
        try:
            UUID(parts[0])
            UUID(parts[1])
        except ValueError as exc:
            raise ValueError("Invalid storage key") from exc
        filename = parts[2]
        if filename not in {"thumbnail.jpg", "original.mp4", "original.mov", "original.webm"}:
            raise ValueError("Invalid storage key")
        path = self.root.joinpath(*parts).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("Storage path is outside the storage root")
        return path
