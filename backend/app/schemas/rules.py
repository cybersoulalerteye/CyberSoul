"""Validated request shapes for transparent, rule-based prioritisation."""

import re
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, Field, StrictInt, field_validator, model_validator


def _segments_intersect(a, b, c, d) -> bool:
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    def on_segment(p, q, r):
        return (min(p[0], r[0]) <= q[0] <= max(p[0], r[0])
                and min(p[1], r[1]) <= q[1] <= max(p[1], r[1]))
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return (o1 * o2 < 0 and o3 * o4 < 0) or any((o == 0 and on_segment(p, q, r)) for o, p, q, r in (
        (o1, a, c, b), (o2, a, d, b), (o3, c, a, d), (o4, c, b, d)))


class Point(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class Zone(BaseModel):
    """Normalized polygon with distinct points and no self-intersections."""

    polygon: list[Point] = Field(min_length=3, max_length=200)

    @model_validator(mode="after")
    def valid_polygon(self):
        points = [(point.x, point.y) for point in self.polygon]
        if len(set(points)) < 3:
            raise ValueError("Zone polygon must have at least three distinct points.")
        count = len(points)
        for i in range(count):
            a, b = points[i], points[(i + 1) % count]
            if a == b:
                raise ValueError("Zone polygon cannot contain a zero-length edge.")
            for j in range(i + 1, count):
                if j in {i, (i + 1) % count} or (j + 1) % count in {i, (i + 1) % count}:
                    continue
                if _segments_intersect(a, b, points[j], points[(j + 1) % count]):
                    raise ValueError("Zone polygon cannot self-intersect.")
        return self


class TimeWindow(BaseModel):
    """Weekday selection uses Sunday=0; overnight windows follow their start day."""

    days: list[StrictInt] = Field(
        default_factory=lambda: list(range(7)), min_length=1, max_length=7
    )
    start: str = Field(
        validation_alias=AliasChoices("from", "start"),
        serialization_alias="from",
    )
    end: str = Field(
        validation_alias=AliasChoices("to", "end"),
        serialization_alias="to",
    )

    @field_validator("days")
    @classmethod
    def valid_days(cls, value: list[int]) -> list[int]:
        if any(day < 0 or day > 6 for day in value):
            raise ValueError("Days must be integers from 0 (Sunday) through 6 (Saturday).")
        if len(set(value)) != len(value):
            raise ValueError("Days cannot contain duplicates.")
        return sorted(value)

    @field_validator("start", "end")
    @classmethod
    def valid_time(cls, value: str) -> str:
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Time must use HH:MM.")
        return value

    @model_validator(mode="after")
    def nonzero_window(self):
        if self.start == self.end:
            raise ValueError("Window start and end must differ.")
        return self


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    event_type: Literal["restricted_zone_intrusion"]
    zone: Zone
    persistence_s: StrictInt = Field(default=0, ge=0, le=3600)
    cooldown_s: StrictInt = Field(default=0, ge=0, le=86400)
    time_window: TimeWindow | None = None
    priority: Literal["high", "medium", "low"] = "medium"
    enabled: bool = True
    site_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def trimmed_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Rule name cannot be blank.")
        return value


class RulePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    zone: Zone | None = None
    persistence_s: StrictInt | None = Field(default=None, ge=0, le=3600)
    cooldown_s: StrictInt | None = Field(default=None, ge=0, le=86400)
    time_window: TimeWindow | None = None
    priority: Literal["high", "medium", "low"] | None = None
    enabled: bool | None = None


class DetectionSample(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    confidence: float | None = Field(default=None, ge=0, le=1)
    tracker_id: str | None = Field(default=None, max_length=100)
    frame_ts_s: float = Field(ge=0)
    bbox: dict


class RulePreview(BaseModel):
    detections: list[DetectionSample] = Field(max_length=5000)
    timestamp: str | None = None
    site_id: UUID | None = None

    @field_validator("timestamp")
    @classmethod
    def valid_timestamp(cls, value: str | None) -> str | None:
        if value is not None:
            from datetime import datetime
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("timestamp must be ISO 8601.") from exc
        return value
