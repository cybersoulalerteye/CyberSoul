"""Incident lifecycle, transition rules, deduplication, and audit orchestration."""

from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models import (
    Detection,
    Evidence,
    Incident,
    IncidentAction,
    ProcessingJob,
    Rule,
    RuleVersion,
    Site,
    User,
)
from ..pagination import decode_incident_cursor
from ..rules.priority import PriorityRuleEngine
from ..repositories.auth import AuditRepository, UserRepository
from ..repositories.incidents import (
    DetectionRepository,
    EvidenceRepository,
    IncidentActionRepository,
    IncidentRepository,
    ProcessingJobRepository,
    VideoAssetRepository,
)

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "new": {"assigned"},
    "assigned": {"acknowledged"},
    "acknowledged": {"investigating"},
    "investigating": {"escalated", "resolved"},
    "escalated": {"investigating", "resolved"},
    "resolved": {"closed"},
    "closed": set(),
}

DETECTION_GROUP_WINDOW_S = 30


class IncidentService:
    def __init__(self, session: Session, *, allow_uncertain_resolution: bool = False) -> None:
        self.session = session
        self.allow_uncertain_resolution = allow_uncertain_resolution
        self.incidents = IncidentRepository(session)
        self.evidence = EvidenceRepository(session)
        self.actions = IncidentActionRepository(session)
        self.detections = DetectionRepository(session)
        self.jobs = ProcessingJobRepository(session)
        self.assets = VideoAssetRepository(session)
        self.users = UserRepository(session)
        self.audit = AuditRepository(session)

    def list_incidents(self, site_ids: set[UUID], **filters) -> list[Incident]:
        requested_site = filters.pop("site", None)
        created_from = filters.pop("from_", None)
        created_to = filters.pop("to", None)
        cursor_token = filters.pop("cursor", None)
        cursor = None
        if cursor_token is not None:
            try:
                cursor = decode_incident_cursor(cursor_token)
            except ValueError as exc:
                raise ApiError(
                    "validation_error", "The incident cursor is invalid.", 422
                ) from exc
        if requested_site is not None and requested_site not in site_ids:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
        return self.incidents.search(site_ids, site_id=requested_site,
                                     created_from=created_from, created_to=created_to,
                                     cursor=cursor, **filters)

    def record_view(self, actor: User, incident: Incident, ip: str | None) -> None:
        self._action(
            actor, incident, "viewed", {"source": "incident_detail"},
            to_value="viewed",
        )
        self.audit.record(
            action="view", object_type="incident", object_id=incident.short_code,
            user_id=actor.id, org_id=actor.org_id, ip=ip,
            details={"source": "incident_detail"},
        )
        self._commit()

    def record_export(
        self,
        actor: User,
        incidents: list[Incident],
        *,
        object_type: str,
        object_id: str,
        ip: str | None,
        count: int,
    ) -> None:
        for incident in incidents:
            self._action(
                actor, incident, "exported", {"format": "csv"},
                to_value="exported",
            )
            self.audit.record(
                action="export", object_type="incident",
                object_id=incident.short_code, user_id=actor.id,
                org_id=actor.org_id, ip=ip,
                details={"format": "csv", "count": 1},
            )
        if object_type != "incident" or not incidents:
            self.audit.record(
                action="export", object_type=object_type, object_id=object_id,
                user_id=actor.id, org_id=actor.org_id, ip=ip,
                details={"format": "csv", "count": count},
            )
        self._commit()

    def get_incident(self, incident_id: str, site_ids: set[UUID]) -> Incident:
        incident = self.incidents.get_for_sites(incident_id, site_ids)
        if incident is None:
            raise ApiError("incident_not_found", "Incident not found.", 404)
        return incident

    def create(
        self,
        actor: User,
        site_ids: set[UUID],
        *,
        site_id: UUID,
        source_id: UUID | None,
        video_asset_id: UUID | None,
        detection_ids: list[UUID] | None,
        clip_start_s: float | None,
        clip_end_s: float | None,
        incident_type: str,
        ip: str | None,
        priority_override: str | None = None,
        priority_reason_override: str | None = None,
        dedupe_identity: str | None = None,
        system_generated: bool = False,
        selected_rule: Rule | None = None,
    ) -> tuple[Incident, bool]:
        if not system_generated:
            self._require_operator(actor)
        if site_id not in site_ids:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
        site = self.session.get(Site, site_id)
        if site is None or site.org_id != actor.org_id:
            raise ApiError("not_found", "Site not found.", 404)

        detections: list[Detection] = []
        processing_job: ProcessingJob | None = None
        if detection_ids:
            detections = self.detections.get_group_for_sites(detection_ids, site_ids)
            if len(detections) != len(set(detection_ids)):
                raise ApiError("invalid_detections", "One or more detections are unavailable.", 422)
            asset_ids = {item.video_asset_id for item in detections}
            if len(asset_ids) != 1:
                raise ApiError("invalid_detection_group", "Detections must belong to one recorded asset.", 422)
            video_asset_id = next(iter(asset_ids))
            detection_job_ids = {item.processing_job_id for item in detections}
            if len(detection_job_ids) != 1:
                raise ApiError("invalid_detection_group", "Detections must come from one processing job.", 422)
            jobs = self.jobs.for_assets(detection_job_ids, asset_ids)
            job_by_id = {item.id: item for item in jobs}
            if any(
                item.processing_job_id not in job_by_id
                or job_by_id[item.processing_job_id].video_asset_id != video_asset_id
                or job_by_id[item.processing_job_id].status != "completed"
                for item in detections
            ):
                raise ApiError("unaccepted_detections", "Detections must come from completed processing jobs.", 422)
            processing_job = job_by_id[next(iter(detection_job_ids))]
            frames = [float(item.frame_ts_s) for item in detections]
            start = min(frames)
            end = max(frames)
            if int(start // DETECTION_GROUP_WINDOW_S) != int(end // DETECTION_GROUP_WINDOW_S):
                raise ApiError("invalid_detection_group", "Detections must fall within one 30-second group.", 422)
            trackers = {item.tracker_id for item in detections}
            labels = {item.label for item in detections}
            if len(trackers) != 1 or (None in trackers and len(labels) != 1):
                raise ApiError("invalid_detection_group", "Detections must share a tracker or untracked label.", 422)
            group_identity = next(iter(trackers)) or next(iter(labels))
            group_basis = f"evaluated:{dedupe_identity}" if dedupe_identity else f"tracker:{group_identity}"
            bucket = int(start // DETECTION_GROUP_WINDOW_S)
            clip_start_s, clip_end_s = start, end
        else:
            group_basis = f"clip:{clip_start_s:.3f}:{clip_end_s:.3f}"
            bucket = 0

        asset = self.assets.get_for_sites(video_asset_id, site_ids) if video_asset_id else None
        if asset is None or asset.site_id != site_id:
            raise ApiError("invalid_evidence", "Recorded evidence does not belong to this site.", 422)
        if asset.status != "ready":
            raise ApiError("invalid_evidence", "Recorded evidence is not ready for review.", 422)
        if processing_job is None:
            processing_job = self.session.scalar(
                select(ProcessingJob)
                .where(ProcessingJob.video_asset_id == asset.id,
                       ProcessingJob.status == "completed")
                .order_by(ProcessingJob.completed_at.desc().nullslast(), ProcessingJob.id.desc())
                .limit(1)
            )
        if processing_job is None:
            raise ApiError("processing_job_required", "Incident provenance requires a completed processing job.", 409)
        if detections and clip_start_s is not None and clip_end_s == clip_start_s:
            clip_end_s = (
                min(clip_start_s + 0.001, float(asset.duration_s))
                if asset.duration_s is not None
                else clip_start_s + 0.001
            )
        if (clip_start_s is None or clip_end_s is None or clip_start_s < 0
                or clip_end_s <= clip_start_s):
            raise ApiError("invalid_evidence", "Evidence clip bounds are invalid.", 422)
        if asset.duration_s is not None and clip_end_s > float(asset.duration_s):
            raise ApiError("invalid_evidence", "Evidence clip exceeds the recorded asset duration.", 422)
        if source_id is None:
            source_id = asset.source_id
        elif source_id != asset.source_id:
            raise ApiError("invalid_source", "Source does not match the recorded asset.", 422)

        rule = selected_rule or PriorityRuleEngine(self.session).select_rule(
            site_id, incident_type, actor.org_id
        )
        if (
            rule is None
            or not rule.enabled
            or rule.org_id != actor.org_id
            or rule.event_type != incident_type
            or (rule.site_id is not None and rule.site_id != site_id)
        ):
            raise ApiError("no_matching_rule", "No enabled priority rule matches this incident type.", 422)
        if self.session.scalar(select(RuleVersion.id).where(
            RuleVersion.rule_id == rule.id,
            RuleVersion.version == rule.version,
        )) is None:
            raise RuntimeError("Selected rule is missing its immutable version snapshot.")
        explanation = PriorityRuleEngine.explain(
            rule, persistence_s=(max(frames) - min(frames)) if detections else 0,
            at=asset.captured_at or datetime.now(timezone.utc), timezone_name=site.timezone,
        )
        priority_reason = priority_reason_override or f"{explanation['priority_reason']} (rule: {rule.name})"
        dedupe_group_key = sha256(
            f"{site_id}:{asset.id}:{incident_type}:{group_basis}:{bucket}".encode("utf-8")
        ).hexdigest()
        existing = self.incidents.get_by_dedupe_group_key_for_sites(dedupe_group_key, site_ids)
        if existing is not None:
            return existing, False

        incident = Incident(
            org_id=site.org_id,
            site_id=site_id,
            source_id=source_id,
            video_asset_id=asset.id,
            processing_job_id=processing_job.id,
            model_id=processing_job.model_id,
            rule_id=rule.id,
            rule_version=rule.version,
            type=incident_type,
            priority=priority_override or explanation["priority"],
            priority_reason=priority_reason,
            priority_factors_json=explanation["factors"],
            status="new",
            dedupe_group_key=dedupe_group_key,
            related_incident_ids_json=[],
        )
        self.session.add(incident)
        try:
            self.session.flush()
            self.session.add(Evidence(
                incident_id=incident.id,
                video_asset_id=asset.id,
                clip_start_s=clip_start_s,
                clip_end_s=clip_end_s,
                # Logical reference to the source asset and clip bounds; no copy is made here.
                storage_key=f"asset:{asset.id}#{clip_start_s:.3f}-{clip_end_s:.3f}",
            ))
            self._action(actor, incident, "created", {
                "source": "detections" if detections else "recorded_evidence",
                "detection_ids": [str(item.id) for item in detections],
                "rule_id": str(rule.id),
                "rule_version": rule.version,
                "processing_job_id": str(processing_job.id),
                "model_id": processing_job.model_id,
                "priority_factors": explanation["factors"],
                "priority_reason": priority_reason,
            }, to_value="new")
            self._audit(actor, incident, "incident.created", ip, {
                "status": "new", "priority": incident.priority, "rule_id": str(rule.id),
                "rule_version": rule.version,
                "processing_job_id": str(processing_job.id),
                "model_id": processing_job.model_id,
            })
            self._commit()
        except IntegrityError as exc:
            self.session.rollback()
            existing = self.incidents.get_by_dedupe_group_key_for_sites(dedupe_group_key, site_ids)
            if existing is not None:
                return existing, False
            raise ApiError("incident_conflict", "Incident could not be created.", 409) from exc
        return incident, True

    def change_status(self, actor: User, incident: Incident, status: str, ip: str | None,
                      note: str | None = None) -> Incident:
        self._require_mutable(actor, incident)
        allowed = ALLOWED_TRANSITIONS[incident.status]
        if status not in allowed:
            raise ApiError("invalid_transition", "Incident status transition is not allowed.", 409,
                           {"from": incident.status, "to": status, "allowed": sorted(allowed)})
        if status == "assigned" and incident.owner_user_id is None:
            raise ApiError("assignment_required", "Assign an owner before moving this incident to Assigned.", 409,
                           {"allowed": sorted(allowed)})
        if status == "resolved":
            label_ok = incident.review_label in {"genuine", "duplicate"}
            uncertain_ok = (self.allow_uncertain_resolution and incident.review_label == "uncertain" and bool(note))
            if not (label_ok or uncertain_ok):
                raise ApiError("resolution_requires_label", "Resolve requires a genuine or duplicate review label.", 409,
                               {"required_labels": ["genuine", "duplicate"],
                                "uncertain_resolution_requires_note": self.allow_uncertain_resolution})
        previous = incident.status
        incident.status = status
        if status == "closed":
            incident.closed_at = datetime.now(timezone.utc)
        action_type = {
            "acknowledged": "acknowledged",
            "escalated": "escalated",
            "resolved": "resolved",
        }.get(status, "status_changed")
        self._action(
            actor, incident, action_type,
            {"from": previous, "to": status, "note": note},
            from_value=previous, to_value=status,
        )
        self._audit(actor, incident, "incident.status_changed", ip, {"from": previous, "to": status})
        if status == "escalated":
            self._audit(
                actor,
                incident,
                "incident.escalated",
                ip,
                {"reason_length": len(note) if note else 0},
            )
        self._commit()
        return incident

    def label(self, actor: User, incident: Incident, review_label: str,
              related_incident_id: str | None, site_ids: set[UUID], ip: str | None,
              note: str | None = None) -> Incident:
        self._require_mutable(actor, incident)
        previous = incident.review_label
        related: Incident | None = None
        if related_incident_id:
            related = self.get_incident(related_incident_id, site_ids)
            if related.id == incident.id:
                raise ApiError("invalid_related_incident", "An incident cannot be related to itself.", 422)
            if related.site_id != incident.site_id:
                raise ApiError("invalid_related_incident", "Related incidents must belong to the same site.", 422)
            if related.status == "closed":
                raise ApiError("incident_closed", "Closed incidents are read-only.", 409,
                               {"allowed": []})
        if review_label == "duplicate" and related is None:
            raise ApiError("related_incident_required", "Choose the incident this one duplicates.", 422)
        if review_label != "duplicate" and related is not None:
            raise ApiError("unexpected_related_incident", "A related incident is only valid for a duplicate label.", 422)
        uncertain_ok = self.allow_uncertain_resolution and review_label == "uncertain" and bool(note)
        if incident.status == "resolved" and review_label not in {"genuine", "duplicate"} and not uncertain_ok:
            raise ApiError("resolution_requires_label", "A resolved incident must retain a genuine or duplicate label.", 409)
        incident.review_label = review_label
        payload = {"from": previous, "to": review_label,
                   "related_incident_id": related.short_code if related else None, "note": note}
        audit_payload = {
            "from": previous,
            "to": review_label,
            "related_incident_id": related.short_code if related else None,
            "note_length": len(note) if note else 0,
        }
        self._action(
            actor, incident, "labeled", payload,
            from_value=previous, to_value=review_label,
        )
        if related is not None:
            self._link_related(incident, related)
        self._audit(actor, incident, "incident.labeled", ip, audit_payload)
        self._commit()
        return incident

    def assign(self, actor: User, incident: Incident, owner_user_id: UUID,
               site_ids: set[UUID], ip: str | None) -> Incident:
        self._require_mutable(actor, incident)
        if incident.owner_user_id is not None:
            raise ApiError("already_assigned", "Incident already has an owner.", 409,
                           {"owner_user_id": str(incident.owner_user_id)})
        if incident.status != "new":
            raise ApiError("invalid_transition", "Only a new incident can be assigned.", 409,
                           {"from": incident.status, "to": "assigned", "allowed": ["assigned"] if incident.status == "new" else []})
        owner = self.session.get(User, owner_user_id)
        if owner is None or owner.org_id != actor.org_id or not owner.is_active:
            raise ApiError("invalid_owner", "Owner is unavailable.", 422)
        if owner.role not in {"admin", "manager", "operator"}:
            raise ApiError("invalid_owner", "Owner must have an operational role.", 422)
        if owner.role not in {"admin", "manager"} and incident.site_id not in self.users.assigned_site_ids(owner.id):
            raise ApiError("invalid_owner", "Owner is not assigned to this site.", 422)
        if incident.site_id not in site_ids:
            raise ApiError("forbidden", "You do not have permission to access this site.", 403)
        incident.owner_user_id = owner.id
        previous = incident.status
        incident.status = "assigned"
        self._action(
            actor, incident, "assigned",
            {"owner_user_id": str(owner.id), "from": previous, "to": "assigned"},
            from_value=previous, to_value="assigned",
        )
        self._audit(actor, incident, "incident.assigned", ip, {
            "owner_user_id": str(owner.id), "from": previous, "to": "assigned"
        })
        self._commit()
        return incident

    def add_note(self, actor: User, incident: Incident, text: str, ip: str | None) -> IncidentAction:
        self._require_mutable(actor, incident)
        incident.updated_at = datetime.now(timezone.utc)
        action = self._action(actor, incident, "noted", {"text": text})
        self._audit(actor, incident, "incident.noted", ip, {"note_length": len(text)})
        self._commit()
        return action

    def escalate(self, actor: User, incident: Incident, reason: str, ip: str | None) -> Incident:
        self._require_mutable(actor, incident)
        return self.change_status(actor, incident, "escalated", ip, note=reason)

    def detail(self, incident: Incident, site_ids: set[UUID]) -> dict:
        return {
            "incident": self.serialize(incident),
            "evidence": [{
                "id": str(item.id), "video_asset_id": str(item.video_asset_id),
                    "clip_start_s": float(item.clip_start_s),
                    "clip_end_s": float(item.clip_end_s),
                "created_at": item.created_at.isoformat(),
            } for item in self.evidence.for_incident(incident.id, site_ids)],
            "actions": [self.serialize_action(item, incident.short_code)
                        for item in self.actions.for_incident(incident.id, site_ids)],
            "related": [{"id": item_id} for item_id in (incident.related_incident_ids_json or [])],
        }

    @staticmethod
    def serialize(incident: Incident) -> dict:
        return {
            "id": incident.short_code, "short_code": incident.short_code,
            "site_id": str(incident.site_id),
            "source_id": str(incident.source_id) if incident.source_id else None,
            "video_asset_id": str(incident.video_asset_id) if incident.video_asset_id else None,
            "processing_job_id": str(incident.processing_job_id) if incident.processing_job_id else None,
            "model_id": incident.model_id,
            "rule_id": str(incident.rule_id) if incident.rule_id else None,
            "rule_version": incident.rule_version,
            "priority_factors": incident.priority_factors_json,
            "type": incident.type, "priority": incident.priority,
            "priority_reason": incident.priority_reason, "status": incident.status,
            "review_label": incident.review_label,
            "owner_user_id": str(incident.owner_user_id) if incident.owner_user_id else None,
            "related_ids": list(incident.related_incident_ids_json or []),
            "created_at": incident.created_at.isoformat(),
            "updated_at": incident.updated_at.isoformat(),
            "closed_at": incident.closed_at.isoformat() if incident.closed_at else None,
        }

    @staticmethod
    def serialize_action(action: IncidentAction, short_code: str) -> dict:
        return {
            "id": str(action.id), "incident_id": short_code,
            "user_id": str(action.user_id) if action.user_id else None,
            "action_type": action.action_type,
            "from_value": action.from_value, "to_value": action.to_value,
            "payload": action.payload_json, "created_at": action.created_at.isoformat(),
        }

    def _action(
        self,
        actor: User,
        incident: Incident,
        action_type: str,
        payload: dict | None = None,
        *,
        from_value: str | None = None,
        to_value: str | None = None,
    ) -> IncidentAction:
        action = IncidentAction(
            incident_id=incident.id, user_id=actor.id,
            action_type=action_type, from_value=from_value, to_value=to_value,
            payload_json=payload,
        )
        self.session.add(action)
        return action

    def _audit(self, actor: User, incident: Incident, action: str,
               ip: str | None, details: dict) -> None:
        self.audit.record(action=action, object_type="incident", object_id=incident.short_code,
                          user_id=actor.id, org_id=actor.org_id, ip=ip, details=details)

    def _link_related(self, left: Incident, right: Incident) -> None:
        left_related = left.related_incident_ids_json or []
        if right.short_code not in left_related:
            left.related_incident_ids_json = [*left_related, right.short_code]

    @staticmethod
    def _require_operator(actor: User) -> None:
        if actor.role == "viewer":
            raise ApiError("forbidden", "You do not have permission to modify incidents.", 403)

    def _require_mutable(self, actor: User, incident: Incident) -> None:
        self._require_operator(actor)
        if incident.status == "closed":
            raise ApiError("incident_closed", "Closed incidents are read-only.", 409,
                           {"allowed": []})

    def _commit(self) -> None:
        try:
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
