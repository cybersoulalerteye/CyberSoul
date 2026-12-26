"""Validated multipart fields and evidence-list filters."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvidenceUploadFields(BaseModel):
    site_id: UUID
    source_id: UUID | None = None
    captured_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @field_validator("captured_at")
    @classmethod
    def captured_at_is_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("captured_at must include a timezone.")
        return value


class EvidenceListFilters(BaseModel):
    site: UUID | None = None
    source_id: UUID | None = None
    status: Literal["queued", "processing", "ready", "failed"] | None = None
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=200, ge=1, le=500)


class DeletionReasonRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=1, max_length=1000)


class DeletionApprovalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    approval_reason: str = Field(min_length=1, max_length=1000)
