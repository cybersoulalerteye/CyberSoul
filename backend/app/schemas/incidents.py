"""Request validation for the incident lifecycle API."""

from datetime import datetime
from html.parser import HTMLParser
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator, field_validator


class _MarkupDetector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found_markup = False

    def handle_starttag(
        self, _tag: str, _attrs: list[tuple[str, str | None]]
    ) -> None:
        self.found_markup = True

    def handle_endtag(self, _tag: str) -> None:
        self.found_markup = True

    def handle_startendtag(
        self, _tag: str, _attrs: list[tuple[str, str | None]]
    ) -> None:
        self.found_markup = True

    def handle_comment(self, _data: str) -> None:
        self.found_markup = True

    def handle_decl(self, _decl: str) -> None:
        self.found_markup = True

    def handle_pi(self, _data: str) -> None:
        self.found_markup = True

    def unknown_decl(self, _data: str) -> None:
        self.found_markup = True


def _require_plain_text(value: str) -> str:
    detector = _MarkupDetector()
    detector.feed(value)
    detector.close()
    if detector.found_markup:
        raise ValueError("HTML markup is not allowed.")
    return value


class IncidentSearch(BaseModel):
    status: Literal["new", "assigned", "acknowledged", "investigating", "escalated", "resolved", "closed"] | None = None
    label: Literal["genuine", "false_positive", "duplicate", "uncertain"] | None = None
    priority: Literal["high", "medium", "low"] | None = None
    site: UUID | None = None
    from_: datetime | None = Field(default=None, alias="from")
    to: datetime | None = None
    q: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=25, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=512)

    @field_validator("from_", "to")
    @classmethod
    def require_timezone(cls, value):
        if value is not None and value.tzinfo is None:
            raise ValueError("Dates must include a timezone, for example Z.")
        return value

    @model_validator(mode="after")
    def validate_range(self):
        if self.from_ and self.to and self.to <= self.from_:
            raise ValueError("The to date must be later than the from date.")
        return self


class CreateIncidentRequest(BaseModel):
    site_id: UUID
    source_id: UUID | None = None
    video_asset_id: UUID | None = None
    detection_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=100)
    clip_start_s: float | None = Field(default=None, ge=0)
    clip_end_s: float | None = Field(default=None, ge=0)
    type: Literal["restricted_zone_intrusion"]

    @model_validator(mode="after")
    def evidence_source_is_valid(self):
        if self.detection_ids:
            if self.video_asset_id is not None or self.clip_start_s is not None or self.clip_end_s is not None:
                raise ValueError("Provide either detection_ids or an evidence clip.")
        elif self.video_asset_id is None or self.clip_start_s is None or self.clip_end_s is None:
            raise ValueError("Provide detection_ids or video_asset_id with clip bounds.")
        if self.clip_start_s is not None and self.clip_end_s is not None and self.clip_end_s <= self.clip_start_s:
            raise ValueError("clip_end_s must be after clip_start_s.")
        return self


class StatusRequest(BaseModel):
    status: Literal["new", "assigned", "acknowledged", "investigating", "escalated", "resolved", "closed"]
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("note")
    @classmethod
    def trim_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Note cannot be blank.")
        return _require_plain_text(value)


class LabelRequest(BaseModel):
    review_label: Literal["genuine", "false_positive", "duplicate", "uncertain"]
    related_incident_id: str | None = Field(default=None, min_length=4, max_length=8)
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("note")
    @classmethod
    def trim_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Note cannot be blank.")
        return _require_plain_text(value)


class AssignRequest(BaseModel):
    owner_user_id: UUID


class NoteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def note_is_trimmed(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Note cannot be blank.")
        return _require_plain_text(value)


class EscalateRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def reason_is_trimmed(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reason cannot be blank.")
        return _require_plain_text(value)
