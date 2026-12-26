"""Worker-facing orchestration for completed recorded-video detections."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models import Detection, ProcessingJob, Site, User, VideoAsset
from ..rules.priority import PriorityRuleEngine, TrackedDetection, evaluate_detections
from .incidents import IncidentService


class RuleEvaluationService:
    """Evaluate completed detections and create one audited incident per candidate."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def evaluate_asset(self, actor: User, allowed_site_ids: set[UUID], asset_id: UUID,
                       ip: str | None = None,
                       processing_job_id: UUID | None = None) -> list[dict]:
        asset = self.session.scalar(select(VideoAsset).where(
            VideoAsset.id == asset_id, VideoAsset.site_id.in_(allowed_site_ids),
            VideoAsset.deleted_at.is_(None), VideoAsset.status == "ready",
        )) if allowed_site_ids else None
        if asset is None:
            raise ApiError("not_found", "Recorded asset not found.", 404)
        site = self.session.get(Site, asset.site_id)
        if site is None or site.org_id != actor.org_id:
            raise ApiError("not_found", "Recorded asset not found.", 404)
        rule = PriorityRuleEngine(self.session).select_rule(
            asset.site_id, "restricted_zone_intrusion", actor.org_id
        )
        if rule is None:
            return []
        if processing_job_id is None:
            processing_job_id = self.session.scalar(
                select(ProcessingJob.id)
                .where(ProcessingJob.video_asset_id == asset.id,
                       ProcessingJob.status == "completed")
                .order_by(ProcessingJob.completed_at.desc().nullslast(), ProcessingJob.id.desc())
                .limit(1)
            )
        if processing_job_id is None:
            return []
        rows = list(self.session.scalars(
            select(Detection).join(ProcessingJob, Detection.processing_job_id == ProcessingJob.id)
            .where(Detection.video_asset_id == asset.id, ProcessingJob.status == "completed",
                   ProcessingJob.id == processing_job_id)
            .order_by(Detection.frame_ts_s)
        ))
        tracked_detections: list[TrackedDetection] = [
            {
                "id": str(row.id),
                "label": row.label,
                "confidence": float(row.confidence) if row.confidence is not None else None,
                "bbox": row.bbox_json,
                "frame_ts_s": float(row.frame_ts_s),
                "tracker_id": row.tracker_id,
            }
            for row in rows
        ]
        candidates = evaluate_detections(rule, tracked_detections, at=asset.captured_at,
                                         timezone_name=site.timezone)
        incidents = IncidentService(self.session)
        results = []
        for candidate in candidates:
            detection_ids = [UUID(value) for value in candidate.detection_ids]
            # Incident inputs are bounded to one 30-second frame-time bucket.
            bucket = int(candidate.start_s // 30)
            if int(candidate.end_s // 30) != bucket:
                selected = [row for row in rows if row.id in set(detection_ids)
                            and int(float(row.frame_ts_s) // 30) == bucket]
                detection_ids = [row.id for row in selected]
                if not detection_ids:
                    continue
            selected_times = [float(row.frame_ts_s) for row in rows if row.id in set(detection_ids)]
            clip_start, clip_end = min(selected_times), max(selected_times)
            incident, created = incidents.create(
                actor, allowed_site_ids, site_id=asset.site_id, source_id=asset.source_id,
                video_asset_id=asset.id, detection_ids=detection_ids,
                clip_start_s=clip_start, clip_end_s=clip_end,
                incident_type=rule.event_type, ip=ip,
                priority_override=candidate.priority,
                priority_reason_override=f"{candidate.priority_reason} (rule: {rule.name})",
                dedupe_identity=candidate.tracker_id,
                system_generated=True,
                selected_rule=rule,
            )
            results.append({"incident_id": incident.short_code, "created": created,
                            "track_id": candidate.tracker_id,
                            "priority": candidate.priority,
                            "priority_reason": candidate.priority_reason})
        return results
