"""Rule selection and explainable rule-based priority computation."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any, NotRequired, TypedDict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Rule

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class PriorityRuleEngine:
    """Select a matching rule; detection confidence is intentionally unused."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def select_rule(self, site_id: UUID, event_type: str, org_id: UUID | None = None) -> Rule | None:
        if org_id is None:
            from ..models import Site
            site = self.session.get(Site, site_id)
            org_id = site.org_id if site else None
        candidates = list(self.session.scalars(select(Rule).where(
            Rule.enabled.is_(True),
            Rule.event_type == event_type,
            (Rule.site_id == site_id) | ((Rule.site_id.is_(None)) & (Rule.org_id == org_id)),
        )))
        candidates.sort(key=lambda rule: (
            rule.site_id != site_id,
            PRIORITY_ORDER[rule.priority],
            rule.name,
        ))
        return candidates[0] if candidates else None

    @staticmethod
    def explain(rule: Rule, *, persistence_s: float = 0,
                at: datetime | None = None, timezone_name: str = "UTC") -> dict:
        """Return a priority and human-readable factors; confidence is not an input."""
        factors = ["restricted zone"] if rule.event_type == "restricted_zone_intrusion" else []
        local_at = at or datetime.now(ZoneInfo("UTC"))
        window = rule.time_window_json or {}
        if window:
            try:
                local_at = local_at.astimezone(ZoneInfo(timezone_name))
                start = time.fromisoformat(window.get("from", window.get("start")))
                end = time.fromisoformat(window.get("to", window.get("end")))
                current = local_at.timetz().replace(tzinfo=None)
                days = window.get("days", range(7))
                active_days = set(days)
                day = (local_at.weekday() + 1) % 7
                if start < end:
                    inside = day in active_days and start <= current < end
                elif start > end:
                    inside = (
                        (day in active_days and current >= start)
                        or ((day - 1) % 7 in active_days and current < end)
                    )
                else:
                    inside = False
                if inside:
                    factors.append(
                        f"after-hours ({start.strftime('%H:%M')}–{end.strftime('%H:%M')})"
                    )
            except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
                pass
        if rule.persistence_s > 0 and persistence_s >= rule.persistence_s:
            factors.append(f"persistence {persistence_s:g}s")
        priority = rule.priority
        # Explicit operational factors can raise a configured baseline by one level.
        if len(factors) >= 2 and priority in {"low", "medium"}:
            priority = "high"
        elif factors and priority == "low":
            priority = "medium"
        reason = f"{priority.title()} — " + (" + ".join(factors) if factors else f"matched rule: {rule.name}")
        return {"priority": priority, "priority_reason": reason, "factors": factors}


def point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    """Ray-casting point test. Polygon boundary counts as inside."""
    x, y = point
    inside = False
    for index, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(index + 1) % len(polygon)]
        cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
        if abs(cross) < 1e-9 and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
            return True
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def detection_center(bbox: dict) -> tuple[float, float] | None:
    """Read common xyxy/xywh/center bbox shapes without inferring missing geometry."""
    try:
        if all(key in bbox for key in ("x1", "y1", "x2", "y2")):
            return ((float(bbox["x1"]) + float(bbox["x2"])) / 2,
                    (float(bbox["y1"]) + float(bbox["y2"])) / 2)
        if all(key in bbox for key in ("left", "top", "width", "height")):
            return (float(bbox["left"]) + float(bbox["width"]) / 2,
                    float(bbox["top"]) + float(bbox["height"]) / 2)
        if all(key in bbox for key in ("x", "y", "w", "h")):
            return (float(bbox["x"]) + float(bbox["w"]) / 2,
                    float(bbox["y"]) + float(bbox["h"]) / 2)
        if "center_x" in bbox and "center_y" in bbox:
            return float(bbox["center_x"]), float(bbox["center_y"])
    except (TypeError, ValueError):
        return None
    return None


class TrackedDetection(TypedDict):
    """Contract from ML tracking output into rule evaluation for one video asset."""

    label: str
    confidence: float | None
    bbox: dict[str, Any]
    frame_ts_s: float
    tracker_id: str | None
    id: NotRequired[str]
    bbox_json: NotRequired[dict[str, Any]]


@dataclass(frozen=True)
class IncidentCandidate:
    tracker_id: str
    start_s: float
    end_s: float
    persistence_s: float
    priority: str
    priority_reason: str
    rule_id: str
    detection_ids: list[str]


def evaluate_detections(rule: Rule, detections: Sequence[TrackedDetection | dict[str, Any]], *,
                        at: datetime | None = None,
                        timezone_name: str = "UTC") -> list[IncidentCandidate]:
    """Group qualifying in-zone detections into one candidate per track."""
    polygon_data = (rule.zone_json or {}).get("polygon", [])
    polygon = [(float(point["x"]), float(point["y"])) if isinstance(point, dict)
               else (float(point[0]), float(point[1])) for point in polygon_data]
    groups: dict[str, list[dict[str, Any]]] = {}
    # Untracked detections are associated by label + IoU/time, rather than per-frame.
    anonymous: list[list[dict[str, Any]]] = []
    for detection in sorted(detections, key=lambda row: float(row.get("frame_ts_s", 0))):
        center = detection_center(detection.get("bbox_json") or detection.get("bbox") or {})
        if detection.get("label") != "person" or center is None or not point_in_polygon(center, polygon):
            continue
        tracker_raw = detection.get("tracker_id")
        tracker = str(tracker_raw).strip() if tracker_raw is not None else ""
        if tracker:
            groups.setdefault(tracker, []).append(dict(detection))
            continue
        bbox = detection.get("bbox_json") or detection.get("bbox") or {}
        matched = None
        for group_id, track_rows in enumerate(anonymous):
            prior = track_rows[-1]
            prior_bbox = prior.get("bbox_json") or prior.get("bbox") or {}
            if (detection.get("label") == prior.get("label")
                    and abs(float(detection.get("frame_ts_s", 0)) - float(prior.get("frame_ts_s", 0))) <= 2
                    and _bbox_iou(bbox, prior_bbox) >= 0.3):
                matched = f"untracked-{group_id}"
                track_rows.append(detection)
                break
        if matched is None:
            anonymous.append([detection])
            matched = f"untracked-{len(anonymous) - 1}"
        groups.setdefault(matched, []).append(detection)
    candidates = []
    grouping_window = max(30.0, rule.cooldown_s)
    for track, track_rows in groups.items():
        batches: list[list[dict]] = []
        for row in track_rows:
            if not batches or float(row.get("frame_ts_s", 0)) - float(batches[-1][-1].get("frame_ts_s", 0)) > grouping_window:
                batches.append([row])
            else:
                batches[-1].append(row)
        for rows in batches:
            start = float(rows[0].get("frame_ts_s", 0))
            end = float(rows[-1].get("frame_ts_s", start))
            persistence = max(0.0, end - start)
            if persistence < rule.persistence_s:
                continue
            explanation = PriorityRuleEngine.explain(rule, persistence_s=persistence, at=at,
                                                     timezone_name=timezone_name)
            candidates.append(IncidentCandidate(track, start, end, persistence,
                                                explanation["priority"],
                                                explanation["priority_reason"], str(rule.id),
                                                [str(row["id"]) for row in rows if row.get("id") is not None]))
    return candidates


def _bbox_iou(left: dict, right: dict) -> float:
    """IoU association for untracked detections with xyxy or xywh boxes."""
    def bounds(box):
        if all(key in box for key in ("x1", "y1", "x2", "y2")):
            return tuple(float(box[key]) for key in ("x1", "y1", "x2", "y2"))
        if all(key in box for key in ("left", "top", "width", "height")):
            x, y = float(box["left"]), float(box["top"])
            return x, y, x + float(box["width"]), y + float(box["height"])
        if all(key in box for key in ("x", "y", "w", "h")):
            x, y = float(box["x"]), float(box["y"])
            return x, y, x + float(box["w"]), y + float(box["h"])
        return None
    try:
        a, b = bounds(left), bounds(right)
    except (TypeError, ValueError):
        return 0
    if a is None or b is None:
        return 0
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    union = area_a + area_b - intersection
    return intersection / union if union else 0
