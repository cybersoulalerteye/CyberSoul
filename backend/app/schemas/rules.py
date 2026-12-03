"""Validated request shapes for transparent, rule-based prioritisation."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator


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
    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def valid_time(cls, value: str) -> str:
        from datetime import time
        try:
            time.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Time must use HH:MM or HH:MM:SS.") from exc
        return value


class RuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    event_type: Literal["restricted_zone_intrusion"]
    zone: Zone
    persistence_s: float = Field(default=0, ge=0, le=86400)
    cooldown_s: float = Field(default=0, ge=0, le=604800)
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
    persistence_s: float | None = Field(default=None, ge=0, le=86400)
    cooldown_s: float | None = Field(default=None, ge=0, le=604800)
    time_window: TimeWindow | None = None
    priority: Literal["high", "medium", "low"] | None = None
    enabled: bool | None = None


class DetectionSample(BaseModel):
    label: str = Field(min_length=1, max_length=100)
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
