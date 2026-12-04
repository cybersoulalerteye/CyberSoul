"""Private evidence media backup and restore coverage."""

from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.backup_status import read_backup_status
from app.storage.local import LocalEvidenceStorage
from scripts.media_backup import backup_media, restore_media


def test_media_backup_and_restore_verify_all_storage_objects(tmp_path: Path) -> None:
    organisation_id, asset_id = uuid4(), uuid4()
    source = LocalEvidenceStorage(tmp_path / "source")
    original_key = source.save(
        BytesIO(b"private media"),
        media_id=f"{organisation_id}/{asset_id}",
        suffix="mp4",
    )
    thumbnail_key = source.save_thumbnail(
        BytesIO(b"thumbnail"), media_id=f"{organisation_id}/{asset_id}"
    )
    status_file = tmp_path / "backup-status.json"

    backup_root = backup_media(
        source, tmp_path / "backups", status_file=status_file
    )
    target = LocalEvidenceStorage(tmp_path / "restored-media")
    restored_count = restore_media(backup_root, target)

    assert restored_count == 2
    assert set(target.list_keys()) == {original_key, thumbnail_key}
    with target.open(original_key) as media, target.open(thumbnail_key) as thumbnail:
        assert media.read() == b"private media"
        assert thumbnail.read() == b"thumbnail"
    assert read_backup_status(status_file).last_media_backup_at is not None


def test_media_backup_rejects_a_destination_inside_the_source(tmp_path: Path) -> None:
    source = LocalEvidenceStorage(tmp_path / "media")

    with pytest.raises(ValueError, match="roots must be separate"):
        backup_media(source, source.root / "backups")
