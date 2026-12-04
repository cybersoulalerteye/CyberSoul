"""Report database/media inconsistencies without modifying stored data."""

import json
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import create_app
from app.extensions import db
from app.models import (
    AuditLog,
    Detection,
    Evidence,
    Incident,
    IncidentAction,
    ProcessingJob,
    VideoAsset,
)
from app.storage.adapters import EvidenceStorage


def _count(session: Session, model: Any) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def build_integrity_report(
    session: Session, storage: EvidenceStorage,
) -> dict[str, Any]:
    assets = list(session.scalars(select(VideoAsset)))
    asset_by_id = {asset.id: asset for asset in assets}
    stored_keys = set(storage.list_keys())
    expected_keys: set[str] = set()
    missing_media_assets = []
    for asset in assets:
        if asset.storage_key is None:
            continue
        expected_keys.add(asset.storage_key)
        media_path = PurePosixPath(asset.storage_key)
        expected_keys.add(f"{media_path.parent.as_posix()}/thumbnail.jpg")
        if asset.storage_key not in stored_keys:
            missing_media_assets.append(str(asset.id))

    evidence_rows = list(session.scalars(select(Evidence)))
    orphaned_evidence = []
    for evidence in evidence_rows:
        asset = asset_by_id.get(evidence.video_asset_id)
        if asset is not None and asset.deleted_at is not None:
            continue
        if evidence.storage_key.startswith("asset:"):
            has_media = asset is not None and asset.storage_key in stored_keys
        else:
            expected_keys.add(evidence.storage_key)
            has_media = evidence.storage_key in stored_keys
        if not has_media:
            orphaned_evidence.append(str(evidence.id))

    orphaned_detections = list(session.scalars(
        select(Detection.id)
        .outerjoin(VideoAsset, Detection.video_asset_id == VideoAsset.id)
        .outerjoin(ProcessingJob, Detection.processing_job_id == ProcessingJob.id)
        .where(VideoAsset.id.is_(None) | ProcessingJob.id.is_(None))
    ))
    unreferenced_keys = stored_keys - expected_keys
    unreferenced_media_asset_ids = sorted({
        pieces[1]
        for key in unreferenced_keys
        if len(pieces := PurePosixPath(key).parts) >= 2
    })
    checks = {
        "missing_media_asset_ids": sorted(missing_media_assets),
        "orphaned_evidence_ids": sorted(map(str, orphaned_evidence)),
        "orphaned_detection_ids": sorted(map(str, orphaned_detections)),
        "unreferenced_media_asset_ids": unreferenced_media_asset_ids,
    }
    has_issues = any(checks.values())
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "issues_found" if has_issues else "ok",
        "counts": {
            "incidents": _count(session, Incident),
            "audit_logs": _count(session, AuditLog),
            "incident_actions": _count(session, IncidentAction),
            "detections": _count(session, Detection),
            "video_assets": len(assets),
            "evidence": len(evidence_rows),
            "media_files": len(stored_keys),
        },
        "checks": checks,
    }


def main() -> None:
    app = create_app()
    with app.app_context():
        report = build_integrity_report(
            db.session, app.extensions["evidence_storage"]
        )
        print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
