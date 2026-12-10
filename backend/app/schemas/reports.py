"""Filters for audit and reporting endpoints."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class AuditFilters(BaseModel):
    user: UUID | None = None
    action: str | None = Field(default=None, max_length=100)
    object_type: str | None = Field(default=None, max_length=100)
    object_id: str | None = Field(default=None, max_length=100)
    from_: datetime | None = Field(default=None, alias="from")
    to: datetime | None = None
    site: UUID | None = None
    limit: int = Field(default=100, ge=1, le=200)
    cursor: str | None = Field(default=None, max_length=512)

    @field_validator("from_", "to")
    @classmethod
    def require_timezone(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Dates must include a timezone, for example Z.")
        return value


class ReportFilters(BaseModel):
    from_: datetime | None = Field(default=None, alias="from")
    to: datetime | None = None
    site: UUID | None = None

    @field_validator("from_", "to")
    @classmethod
    def require_timezone(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Dates must include a timezone, for example Z.")
        return value
