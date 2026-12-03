"""Delete private media objects while preserving relational audit history."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Evidence, Site, VideoAsset
from ..storage.adapters import EvidenceStorage


def remove_asset_media(session: Session, storage: EvidenceStorage, asset: VideoAsset) -> None:
    keys = set(session.scalars(
        select(Evidence.storage_key).where(Evidence.video_asset_id == asset.id)
    ))
    # Incident evidence currently stores logical asset references, not separate files.
    keys = {key for key in keys if not key.startswith("asset:")}
    if asset.storage_key:
        keys.add(asset.storage_key)
        site = session.get(Site, asset.site_id)
        if site is not None:
            keys.add(f"{site.org_id}/{asset.id}/thumbnail.jpg")
    for key in keys:
        storage.delete(key)
