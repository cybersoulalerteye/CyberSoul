"""Deterministic priority selection from enabled site or global rules."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Rule

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class PriorityRuleEngine:
    """Select a matching rule; detection confidence is intentionally unused."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def select_rule(self, site_id: UUID, event_type: str) -> Rule | None:
        candidates = list(self.session.scalars(select(Rule).where(
            Rule.enabled.is_(True),
            Rule.event_type == event_type,
            (Rule.site_id == site_id) | (Rule.site_id.is_(None)),
        )))
        candidates.sort(key=lambda rule: (
            rule.site_id != site_id,
            PRIORITY_ORDER[rule.priority],
            rule.name,
        ))
        return candidates[0] if candidates else None
