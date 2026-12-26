"""MVP relational entities. Enum columns use portable string constraints."""

import secrets
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    event,
    func,
    true,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..extensions import Base
from .types import UTCDateTime


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_incident_code() -> str:
    return secrets.token_hex(2).upper()


def enum_column(
    name: str,
    *values: str,
    nullable: bool = False,
    default: str | None = None,
    server_default: str | None = None,
):
    return mapped_column(
        Enum(
            *values,
            name=name,
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
        ),
        nullable=nullable,
        default=default,
        server_default=server_default,
    )


class Organisation(Base):
    __tablename__ = "organisations"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(ForeignKey("organisations.id"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    verification_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    verification_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    verification_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    role: Mapped[str] = enum_column("user_role", "admin", "manager", "operator", "viewer")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        Index("ix_users_role", "role"),
        Index("uq_users_lower_email", func.lower(email), unique=True),
        Index("uq_users_org_lower_email", "org_id", func.lower(email), unique=True),
        Index("uq_users_google_sub", "google_sub", unique=True),
    )


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(ForeignKey("organisations.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    region: Mapped[str | None] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(
        String(80), nullable=False, default="Asia/Kolkata",
        server_default="Asia/Kolkata",
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_sites_org_name"),)


class UserSite(Base):
    """Site assignments for the site-scoped operator and viewer roles."""

    __tablename__ = "user_sites"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    site_id: Mapped[UUID] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)


class VideoSource(Base):
    __tablename__ = "video_sources"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    site_id: Mapped[UUID] = mapped_column(ForeignKey("sites.id"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = enum_column("video_source_type", "ip_camera", "nvr", "vms", "file")
    make_model: Mapped[str | None] = mapped_column(String(200))
    protocol: Mapped[str] = enum_column("video_source_protocol", "rtsp", "onvif", "vendor_api", "upload")
    status: Mapped[str] = enum_column(
        "source_status", "planned", "testing", "supported", "unsupported",
        default="planned", server_default="planned",
    )
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )


class VideoAsset(Base):
    __tablename__ = "video_assets"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    site_id: Mapped[UUID] = mapped_column(ForeignKey("sites.id"), nullable=False, index=True)
    source_id: Mapped[UUID | None] = mapped_column(ForeignKey("video_sources.id"), index=True)
    # Generated by the application; never copy the supplied filename to disk.
    filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    storage_key: Mapped[str | None] = mapped_column(String(500), unique=True, index=True)
    original_name: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    duration_s: Mapped[Decimal | None] = mapped_column(Numeric)
    captured_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = enum_column(
        "video_asset_status", "queued", "processing", "ready", "failed",
        default="queued", server_default="queued",
    )
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="ck_video_assets_size_positive"),
        Index("ix_video_assets_status", "status"),
    )


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    video_asset_id: Mapped[UUID] = mapped_column(ForeignKey("video_assets.id"), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(
        String(120), nullable=False, default="stub-v1",
        server_default="unknown-legacy-v1", index=True,
    )
    status: Mapped[str] = enum_column(
        "processing_job_status", "queued", "processing", "completed", "failed",
        default="queued", server_default="queued",
    )
    progress_pct: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_code: Mapped[str | None] = mapped_column(String(100))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warnings_json: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True, default=list
    )
    requested_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    queued_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "progress_pct >= 0 AND progress_pct <= 100",
            name="ck_processing_jobs_progress_range",
        ),
        Index("ix_processing_jobs_status", "status"),
        Index("ix_processing_jobs_queued_at", "queued_at"),
    )


class WorkerTask(Base):
    __tablename__ = "worker_tasks"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    task_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = enum_column("worker_task_status", "queued", "processing", "completed", "failed")
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class EvidenceDeletionRequest(Base):
    __tablename__ = "evidence_deletion_requests"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    video_asset_id: Mapped[UUID] = mapped_column(ForeignKey("video_assets.id"), nullable=False, index=True)
    requested_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    approval_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = enum_column("evidence_deletion_status", "pending", "approved", "completed")
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    active_job_id: Mapped[UUID | None] = mapped_column(ForeignKey("processing_jobs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False
    )


class Detection(Base):
    __tablename__ = "detections"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    processing_job_id: Mapped[UUID] = mapped_column(ForeignKey("processing_jobs.id"), nullable=False, index=True)
    video_asset_id: Mapped[UUID] = mapped_column(ForeignKey("video_assets.id"), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    bbox_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False
    )
    frame_ts_s: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    tracker_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_detections_confidence_range"),
        CheckConstraint("frame_ts_s >= 0", name="ck_detections_frame_time_nonnegative"),
        CheckConstraint("label IN ('person', 'vehicle', 'other')", name="ck_detections_label"),
        Index("ix_detections_video_asset_label", "video_asset_id", "label"),
    )


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    short_code: Mapped[str] = mapped_column(String(8), nullable=False, default=new_incident_code)
    org_id: Mapped[UUID] = mapped_column(ForeignKey("organisations.id"), nullable=False)
    site_id: Mapped[UUID] = mapped_column(ForeignKey("sites.id"), nullable=False, index=True)
    source_id: Mapped[UUID | None] = mapped_column(ForeignKey("video_sources.id"), index=True)
    video_asset_id: Mapped[UUID | None] = mapped_column(ForeignKey("video_assets.id"), index=True)
    processing_job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("processing_jobs.id", ondelete="RESTRICT"), index=True
    )
    model_id: Mapped[str] = mapped_column(
        String(120), nullable=False, default="unknown-legacy-v1",
        server_default="unknown-legacy-v1", index=True,
    )
    rule_id: Mapped[UUID | None] = mapped_column(ForeignKey("rules.id"))
    rule_version: Mapped[int | None] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(100), nullable=False)
    priority: Mapped[str] = enum_column("incident_priority", "high", "medium", "low")
    priority_reason: Mapped[str] = mapped_column(Text, nullable=False)
    priority_factors_json: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    status: Mapped[str] = enum_column(
        "incident_status", "new", "assigned", "acknowledged", "investigating", "escalated",
        "resolved", "closed", default="new", server_default="new",
    )
    review_label: Mapped[str | None] = enum_column("incident_review_label", "genuine", "false_positive", "duplicate", "uncertain", nullable=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    dedupe_group_key: Mapped[str | None] = mapped_column(String(255))
    related_incident_ids_json: Mapped[list[str] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True, default=list
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    __table_args__ = (
        CheckConstraint("type IN ('restricted_zone_intrusion')", name="ck_incidents_type"),
        Index("ix_incidents_short_code", "short_code", unique=True),
        Index("ix_incidents_dedupe_group_key", "dedupe_group_key", unique=True),
        Index("ix_incidents_org_site_status", "org_id", "site_id", "status"),
        Index("ix_incidents_site_created_id", "site_id", "created_at", "id"),
        Index("ix_incidents_status_priority_created", "status", "priority", "created_at"),
        Index("ix_incidents_review_label", "review_label"),
        Index("ix_incidents_rule_version", "rule_id", "rule_version"),
    )


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    video_asset_id: Mapped[UUID] = mapped_column(ForeignKey("video_assets.id"), nullable=False, index=True)
    clip_start_s: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    clip_end_s: Mapped[Decimal] = mapped_column(Numeric, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint("clip_start_s >= 0", name="ck_evidence_clip_start_nonnegative"),
        CheckConstraint("clip_end_s > clip_start_s", name="ck_evidence_clip_range"),
    )


class IncidentAction(Base):
    __tablename__ = "incident_actions"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    incident_id: Mapped[UUID] = mapped_column(ForeignKey("incidents.id"), nullable=False)
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    action_type: Mapped[str] = mapped_column(String(100), nullable=False)
    from_value: Mapped[str | None] = mapped_column(Text)
    to_value: Mapped[str | None] = mapped_column(Text)
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "action_type IN ('created', 'status_changed', 'labeled', 'assigned', "
            "'acknowledged', 'escalated', 'noted', 'resolved', 'exported', 'viewed')",
            name="ck_incident_actions_action_type",
        ),
        Index("ix_incident_actions_incident_created", "incident_id", "created_at"),
        Index("ix_incident_actions_action_type", "action_type"),
        Index("ix_incident_actions_user_id", "user_id"),
    )

class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    org_id: Mapped[UUID] = mapped_column(ForeignKey("organisations.id"), nullable=False, index=True)
    site_id: Mapped[UUID | None] = mapped_column(ForeignKey("sites.id"), index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    zone_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False
    )
    persistence_s: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cooldown_s: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    time_window_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    priority: Mapped[str] = enum_column("rule_priority", "high", "medium", "low")
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('restricted_zone_intrusion')",
            name="ck_rules_event_type",
        ),
        CheckConstraint(
            "persistence_s >= 0 AND persistence_s <= 3600",
            name="ck_rules_persistence_range",
        ),
        CheckConstraint(
            "cooldown_s >= 0 AND cooldown_s <= 86400",
            name="ck_rules_cooldown_range",
        ),
        CheckConstraint("version > 0", name="ck_rules_version_positive"),
        Index("ix_rules_event_type", "event_type"),
        Index("ix_rules_enabled", "enabled"),
    )


class RuleVersion(Base):
    __tablename__ = "rule_versions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    rule_id: Mapped[UUID] = mapped_column(
        ForeignKey("rules.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    __table_args__ = (
        UniqueConstraint("rule_id", "version", name="uq_rule_versions_rule_version"),
    )

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    org_id: Mapped[UUID] = mapped_column(
        ForeignKey("organisations.id"), nullable=False
    )
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    object_type: Mapped[str] = mapped_column(String(100), nullable=False)
    object_id: Mapped[str | None] = mapped_column(String(100))
    details_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql")
    )
    ip: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "action IN ('view', 'export', 'status_change', 'assign', 'resolve', "
            "'delete_request', 'footage_view', 'footage_export', 'retention_change', "
            "'permission_change', 'login', 'logout', 'login_failed', 'handover_ack')",
            name="ck_audit_logs_action",
        ),
        CheckConstraint(
            "object_type IN ('incident', 'evidence', 'user', 'rule', 'source', "
            "'site', 'org', 'handover', 'auth')",
            name="ck_audit_logs_object_type",
        ),
        Index("ix_audit_logs_org_created_at", "org_id", "created_at"),
        Index("ix_audit_logs_org_created_id", "org_id", "created_at", "id"),
        Index("ix_audit_logs_user_created_at", "user_id", "created_at"),
        Index("ix_audit_logs_action_created_at", "action", "created_at"),
        Index("ix_audit_logs_object", "object_type", "object_id"),
    )


@event.listens_for(AuditLog, "before_update")
@event.listens_for(AuditLog, "before_delete")
def prevent_audit_log_mutation(*_args: Any) -> None:
    """CURRENT: block audit row edits/deletes through the SQLAlchemy ORM."""
    raise RuntimeError("audit_logs is append-only")


@event.listens_for(IncidentAction, "before_update")
@event.listens_for(IncidentAction, "before_delete")
def prevent_incident_action_mutation(*_args: Any) -> None:
    raise RuntimeError("incident_actions is append-only")


@event.listens_for(Incident, "before_delete")
def prevent_incident_deletion(*_args: Any) -> None:
    raise RuntimeError("Incidents must be closed, not deleted")
