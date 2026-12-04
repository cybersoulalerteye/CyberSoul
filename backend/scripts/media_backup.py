"""Copy private evidence objects to and from an isolated local backup root."""

import argparse
from datetime import datetime, timezone
import hashlib
from pathlib import Path, PurePosixPath
import shutil
from typing import BinaryIO
from uuid import UUID

from app import create_app
from app.services.backup_status import record_media_backup_success
from app.storage.adapters import EvidenceStorage
from app.storage.local import LocalEvidenceStorage


class _DigestingStream:
    def __init__(self, stream: BinaryIO) -> None:
        self.stream = stream
        self.digest = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        block = self.stream.read(size)
        self.digest.update(block)
        return block


def _digest(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    while block := stream.read(1024 * 1024):
        digest.update(block)
    return digest.hexdigest()


def _copy_objects(source: EvidenceStorage, target: EvidenceStorage) -> int:
    source_keys = set(source.list_keys())
    if target.list_keys():
        raise FileExistsError("Media restore destination must be empty.")
    for key in sorted(source_keys):
        pieces = PurePosixPath(key).parts
        if len(pieces) != 3:
            raise ValueError("Media adapter returned an unsupported object key.")
        org_id, asset_id, filename = pieces
        media_id = f"{org_id}/{asset_id}"
        UUID(org_id)
        UUID(asset_id)
        with source.open(key) as stream:
            digesting_stream = _DigestingStream(stream)
            if filename == "thumbnail.jpg":
                copied_key = target.save_thumbnail(
                    digesting_stream, media_id=media_id
                )
            elif filename in {"original.mp4", "original.mov", "original.webm"}:
                copied_key = target.save(
                    digesting_stream,
                    media_id=media_id,
                    suffix=filename.rsplit(".", 1)[1],
                )
            else:
                raise ValueError("Media adapter returned an unsupported object key.")
        if copied_key != key:
            raise RuntimeError("Media backup adapter changed an object key.")
        with target.open(copied_key) as copied:
            if _digest(copied) != digesting_stream.digest.hexdigest():
                raise RuntimeError("Media backup content verification failed.")
    if set(target.list_keys()) != source_keys:
        raise RuntimeError("Media backup verification found a key mismatch.")
    return len(source_keys)


def _reject_nested_roots(source: EvidenceStorage, target_root: Path) -> None:
    source_root = getattr(source, "root", None)
    if source_root is None:
        return
    resolved_source = Path(source_root).resolve()
    resolved_target = target_root.resolve()
    if (
        resolved_source == resolved_target
        or resolved_source.is_relative_to(resolved_target)
        or resolved_target.is_relative_to(resolved_source)
    ):
        raise ValueError("Media backup and source roots must be separate.")


def backup_media(
    source: EvidenceStorage, directory: Path, *, status_file: Path | None = None,
) -> Path:
    _reject_nested_roots(source, directory)
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = directory / f"media-{timestamp}"
    staging = directory / f".media-{timestamp}.tmp"
    staging.mkdir()
    try:
        _copy_objects(source, LocalEvidenceStorage(staging))
        staging.replace(destination)
        if status_file is not None:
            record_media_backup_success(status_file)
        return destination
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def restore_media(source_root: Path, target: EvidenceStorage) -> int:
    source = LocalEvidenceStorage(source_root)
    target_root = getattr(target, "root", None)
    if target_root is not None:
        _reject_nested_roots(source, Path(target_root))
    return _copy_objects(source, target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    backup_parser = commands.add_parser("backup")
    backup_parser.add_argument("--directory", type=Path, required=True)
    restore_parser = commands.add_parser("restore")
    restore_parser.add_argument("--backup", type=Path, required=True)
    restore_parser.add_argument("--target-root", type=Path)
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        storage = app.extensions["evidence_storage"]
        if args.command == "backup":
            destination = backup_media(
                storage,
                args.directory,
                status_file=Path(app.config["BACKUP_STATUS_FILE"]),
            )
            print(destination)
        else:
            target = (
                LocalEvidenceStorage(args.target_root)
                if args.target_root is not None else storage
            )
            print(f"Restored {restore_media(args.backup, target)} media objects")


if __name__ == "__main__":
    main()
