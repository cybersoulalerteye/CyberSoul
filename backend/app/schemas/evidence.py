"""Validated multipart fields and evidence-list filters."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class EvidenceUploadFields(BaseModel):
    site_id: UUID
    source_id: UUID | None = None


class EvidenceListFilters(BaseModel):
    site: UUID | None = None
    source_id: UUID | None = None
    status: Literal["queued", "processing", "ready", "failed"] | None = None
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=200, ge=1, le=500)
