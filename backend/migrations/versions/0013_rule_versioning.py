"""Version and validate rules and retain their incident priority inputs.

Revision ID: 0013_rule_versioning
Revises: 0012_evidence_action_history
Create Date: 2026-12-04
"""

import math
from datetime import time
from uuid import UUID, uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0013_rule_versioning"
down_revision = "0012_evidence_action_history"
branch_labels = None
depends_on = None

_EVENT_TYPES = ("restricted_zone_intrusion",)
_PRIORITIES = ("high", "medium", "low")
_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def _segments_intersect(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    def orient(p, q, r) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on_segment(p, q, r) -> bool:
        return (
            min(p[0], r[0]) <= q[0] <= max(p[0], r[0])
            and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])
        )

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    return (
        (o1 * o2 < 0 and o3 * o4 < 0)
        or (o1 == 0 and on_segment(a, c, b))
        or (o2 == 0 and on_segment(a, d, b))
        or (o3 == 0 and on_segment(c, a, d))
        or (o4 == 0 and on_segment(c, b, d))
    )


def _valid_zone(zone) -> bool:
    if not isinstance(zone, dict):
        return False
    polygon = zone.get("polygon")
    if not isinstance(polygon, list) or not 3 <= len(polygon) <= 200:
        return False
    points = []
    try:
        for point in polygon:
            if not isinstance(point, dict):
                return False
            x, y = float(point["x"]), float(point["y"])
            if not (math.isfinite(x) and math.isfinite(y) and 0 <= x <= 1 and 0 <= y <= 1):
                return False
            points.append((x, y))
    except (KeyError, TypeError, ValueError):
        return False
    if len(set(points)) < 3:
        return False
    count = len(points)
    for i in range(count):
        a, b = points[i], points[(i + 1) % count]
        if a == b:
            return False
        for j in range(i + 1, count):
            if j in {i, (i + 1) % count} or (j + 1) % count in {i, (i + 1) % count}:
                continue
            if _segments_intersect(a, b, points[j], points[(j + 1) % count]):
                return False
    return True


def _normalise_clock(value) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = time.fromisoformat(value)
    except ValueError:
        return None
    if parsed.second or parsed.microsecond:
        return None
    return parsed.strftime("%H:%M")


def _normalise_time_window(value) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        return None
    if value.get("enabled") is False:
        return None
    if set(value) - {"days", "from", "to", "start", "end", "enabled"}:
        return None
    start = _normalise_clock(value.get("from", value.get("start")))
    end = _normalise_clock(value.get("to", value.get("end")))
    if start is None or end is None or start == end:
        return None
    days = value.get("days", list(range(7)))
    if (
        not isinstance(days, list)
        or not 1 <= len(days) <= 7
        or any(type(day) is not int or day < 0 or day > 6 for day in days)
        or len(set(days)) != len(days)
    ):
        return None
    return {"days": sorted(days), "from": start, "to": end}


def _integer_seconds(value, maximum: int) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number.is_integer() and 0 <= number <= maximum


def _normalise_rule_data() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE rules SET org_id = "
        "(SELECT sites.org_id FROM sites WHERE sites.id = rules.site_id) "
        "WHERE org_id IS NULL AND site_id IS NOT NULL"
    ))
    rules = sa.table(
        "rules",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("site_id", sa.Uuid()),
        sa.column("event_type", sa.String()),
        sa.column("zone_json", sa.JSON()),
        sa.column("persistence_s", sa.Float()),
        sa.column("cooldown_s", sa.Float()),
        sa.column("time_window_json", sa.JSON()),
        sa.column("priority", sa.String()),
    )
    sites = sa.table(
        "sites", sa.column("id", sa.Uuid()), sa.column("org_id", sa.Uuid())
    )
    site_orgs = {
        site_id: org_id
        for site_id, org_id in bind.execute(sa.select(sites.c.id, sites.c.org_id))
    }
    updates = []
    invalid_rows = 0
    for row in bind.execute(sa.select(
        rules.c.id, rules.c.org_id, rules.c.site_id, rules.c.event_type,
        rules.c.zone_json, rules.c.persistence_s, rules.c.cooldown_s,
        rules.c.time_window_json, rules.c.priority,
    )):
        valid = (
            row.org_id is not None
            and (row.site_id is None or site_orgs.get(row.site_id) == row.org_id)
            and row.event_type in _EVENT_TYPES
            and row.priority in _PRIORITIES
            and _valid_zone(row.zone_json)
            and _integer_seconds(row.persistence_s, 3600)
            and _integer_seconds(row.cooldown_s, 86400)
        )
        normalized_window = _normalise_time_window(row.time_window_json)
        disabled_window = (
            isinstance(row.time_window_json, dict)
            and row.time_window_json.get("enabled") is False
        )
        if row.time_window_json is not None and normalized_window is None and not disabled_window:
            valid = False
        if not valid:
            invalid_rows += 1
            continue
        if normalized_window != row.time_window_json:
            updates.append((row.id, normalized_window))
    if invalid_rows:
        raise RuntimeError(
            f"Cannot constrain rule configuration: resolve {invalid_rows} "
            "rule row(s) with missing ownership, invalid zones, unsupported "
            "types, or out-of-range values first"
        )
    for rule_id, time_window in updates:
        bind.execute(
            rules.update().where(rules.c.id == rule_id)
            .values(time_window_json=time_window)
        )


def _upgrade_rules(dialect: str) -> None:
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    with op.batch_alter_table(
        "rules", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.alter_column(
            "org_id", existing_type=sa.Uuid(), nullable=False,
        )
        batch_op.alter_column(
            "zone_json", existing_type=sa.JSON(), type_=json_type,
            existing_nullable=True, nullable=False,
            **({"postgresql_using": "zone_json::jsonb"} if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "persistence_s", existing_type=sa.Float(), type_=sa.Integer(),
            existing_nullable=False,
            **({"postgresql_using": "persistence_s::integer"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "cooldown_s", existing_type=sa.Float(), type_=sa.Integer(),
            existing_nullable=False,
            **({"postgresql_using": "cooldown_s::integer"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "time_window_json", existing_type=sa.JSON(), type_=json_type,
            existing_nullable=True,
            **({"postgresql_using": "time_window_json::jsonb"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "enabled", existing_type=sa.Boolean(), existing_nullable=False,
            server_default=sa.true(),
        )
        batch_op.add_column(sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False,
        ))
        batch_op.create_check_constraint(
            "ck_rules_event_type", "event_type IN ('restricted_zone_intrusion')"
        )
        batch_op.create_check_constraint(
            "ck_rules_persistence_range", "persistence_s >= 0 AND persistence_s <= 3600"
        )
        batch_op.create_check_constraint(
            "ck_rules_cooldown_range", "cooldown_s >= 0 AND cooldown_s <= 86400"
        )
        batch_op.create_check_constraint("ck_rules_version_positive", "version > 0")
    op.create_index("ix_rules_event_type", "rules", ["event_type"])
    op.create_index("ix_rules_enabled", "rules", ["enabled"])


def _create_rule_versions(dialect: str) -> None:
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    op.create_table(
        "rule_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["rule_id"], ["rules.id"], name="fk_rule_versions_rule_id_rules",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_rule_versions"),
        sa.UniqueConstraint(
            "rule_id", "version", name="uq_rule_versions_rule_version"
        ),
    )
    rules = sa.table(
        "rules",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("site_id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("event_type", sa.String()),
        sa.column("zone_json", json_type),
        sa.column("persistence_s", sa.Integer()),
        sa.column("cooldown_s", sa.Integer()),
        sa.column("time_window_json", json_type),
        sa.column("priority", sa.String()),
        sa.column("enabled", sa.Boolean()),
        sa.column("version", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    versions = sa.table(
        "rule_versions",
        sa.column("id", sa.Uuid()),
        sa.column("rule_id", sa.Uuid()),
        sa.column("version", sa.Integer()),
        sa.column("snapshot_json", json_type),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    snapshots = []
    for row in op.get_bind().execute(sa.select(
        rules.c.id, rules.c.org_id, rules.c.site_id, rules.c.name,
        rules.c.event_type, rules.c.zone_json, rules.c.persistence_s,
        rules.c.cooldown_s, rules.c.time_window_json, rules.c.priority,
        rules.c.enabled, rules.c.version, rules.c.created_at, rules.c.updated_at,
    )):
        snapshot = {
            "id": str(row.id),
            "org_id": str(row.org_id),
            "site_id": str(row.site_id) if row.site_id else None,
            "name": row.name,
            "event_type": row.event_type,
            "zone_json": row.zone_json,
            "persistence_s": row.persistence_s,
            "cooldown_s": row.cooldown_s,
            "time_window_json": row.time_window_json,
            "priority": row.priority,
            "enabled": row.enabled,
            "version": row.version,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }
        snapshots.append({
            "id": uuid4(),
            "rule_id": row.id,
            "version": row.version,
            "snapshot_json": snapshot,
            "created_at": row.updated_at,
        })
    if snapshots:
        op.get_bind().execute(versions.insert(), snapshots)


def _backfill_incident_rule_versions(dialect: str) -> None:
    bind = op.get_bind()
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    incidents = sa.table(
        "incidents",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("site_id", sa.Uuid()),
        sa.column("rule_id", sa.Uuid()),
        sa.column("rule_version", sa.Integer()),
    )
    actions = sa.table(
        "incident_actions",
        sa.column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite")),
        sa.column("incident_id", sa.Uuid()),
        sa.column("action_type", sa.String()),
        sa.column("payload_json", json_type),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rules = sa.table(
        "rules",
        sa.column("id", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
        sa.column("site_id", sa.Uuid()),
        sa.column("version", sa.Integer()),
    )
    rule_by_id = {
        rule_id: (org_id, site_id, version)
        for rule_id, org_id, site_id, version in bind.execute(
            sa.select(rules.c.id, rules.c.org_id, rules.c.site_id, rules.c.version)
        )
    }
    incident_data = {
        incident_id: (org_id, site_id)
        for incident_id, org_id, site_id in bind.execute(
            sa.select(incidents.c.id, incidents.c.org_id, incidents.c.site_id)
        )
    }
    created_actions = bind.execute(
        sa.select(
            actions.c.incident_id, actions.c.payload_json,
        )
        .where(actions.c.action_type == "created")
        .order_by(actions.c.created_at, actions.c.id)
    )
    updates = []
    for incident_id, payload in created_actions:
        incident_scope = incident_data.get(incident_id)
        if not incident_scope or not isinstance(payload, dict):
            continue
        value = payload.get("rule_id")
        try:
            rule_id = UUID(str(value))
        except (TypeError, ValueError):
            continue
        rule_data = rule_by_id.get(rule_id)
        if rule_data is None:
            continue
        org_id, site_id = incident_scope
        rule_org_id, rule_site_id, version = rule_data
        if rule_org_id != org_id or (rule_site_id is not None and rule_site_id != site_id):
            raise RuntimeError(
                f"Cannot associate incident {incident_id} with a rule from another scope"
            )
        updates.append((incident_id, rule_id, version))
    for incident_id, rule_id, version in updates:
        bind.execute(
            incidents.update().where(incidents.c.id == incident_id)
            .values(rule_id=rule_id, rule_version=version)
        )


def _upgrade_incidents(dialect: str) -> None:
    bind = op.get_bind()
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    uuid_type = sa.Uuid().compile(dialect=bind.dialect)
    integer_type = sa.Integer().compile(dialect=bind.dialect)
    factors_type = json_type.compile(dialect=bind.dialect)
    op.execute(
        f"ALTER TABLE incidents ADD COLUMN rule_id {uuid_type} "
        "CONSTRAINT fk_incidents_rule_id_rules REFERENCES rules (id)"
    )
    op.execute(
        f"ALTER TABLE incidents ADD COLUMN rule_version {integer_type}"
    )
    op.execute(
        f"ALTER TABLE incidents ADD COLUMN priority_factors_json {factors_type}"
    )
    _backfill_incident_rule_versions(dialect)
    op.create_index(
        "ix_incidents_rule_version", "incidents", ["rule_id", "rule_version"]
    )


def upgrade() -> None:
    _normalise_rule_data()
    dialect = op.get_bind().dialect.name
    _upgrade_rules(dialect)
    _create_rule_versions(dialect)
    _upgrade_incidents(dialect)


def _assert_downgrade_is_safe() -> None:
    bind = op.get_bind()
    updated_rules = bind.execute(sa.text(
        "SELECT COUNT(*) FROM rules WHERE version > 1"
    )).scalar_one()
    if updated_rules:
        raise RuntimeError(
            f"Cannot downgrade rule version history: {updated_rules} rule(s) "
            "have updates that would be discarded"
        )
    rules = sa.table(
        "rules",
        sa.column("time_window_json", sa.JSON()),
    )
    for (window,) in bind.execute(sa.select(rules.c.time_window_json)):
        if window is not None and window.get("days") != list(range(7)):
            raise RuntimeError(
                "Cannot downgrade weekday-specific time windows without losing "
                "their day selection"
            )


def _downgrade_incidents() -> None:
    op.drop_index("ix_incidents_rule_version", table_name="incidents")
    op.execute("ALTER TABLE incidents DROP COLUMN priority_factors_json")
    op.execute("ALTER TABLE incidents DROP COLUMN rule_version")
    op.execute("ALTER TABLE incidents DROP COLUMN rule_id")


def _downgrade_rules(dialect: str) -> None:
    rules = sa.table(
        "rules",
        sa.column("id", sa.Uuid()),
        sa.column("time_window_json", sa.JSON()),
    )
    for rule_id, window in op.get_bind().execute(
        sa.select(rules.c.id, rules.c.time_window_json)
    ):
        if window is not None:
            legacy = {"start": window["from"], "end": window["to"]}
            op.get_bind().execute(
                rules.update().where(rules.c.id == rule_id)
                .values(time_window_json=legacy)
            )
    op.drop_index("ix_rules_event_type", table_name="rules")
    op.drop_index("ix_rules_enabled", table_name="rules")
    with op.batch_alter_table(
        "rules", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("ck_rules_event_type", type_="check")
        batch_op.drop_constraint("ck_rules_persistence_range", type_="check")
        batch_op.drop_constraint("ck_rules_cooldown_range", type_="check")
        batch_op.drop_constraint("ck_rules_version_positive", type_="check")
        batch_op.drop_column("version")
        batch_op.alter_column(
            "org_id", existing_type=sa.Uuid(), nullable=True,
        )
        batch_op.alter_column(
            "zone_json", existing_type=(
                postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
            ),
            type_=sa.JSON(), existing_nullable=False, nullable=True,
            **({"postgresql_using": "zone_json::json"} if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "persistence_s", existing_type=sa.Integer(), type_=sa.Float(),
            existing_nullable=False,
            **({"postgresql_using": "persistence_s::double precision"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "cooldown_s", existing_type=sa.Integer(), type_=sa.Float(),
            existing_nullable=False,
            **({"postgresql_using": "cooldown_s::double precision"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "time_window_json",
            existing_type=(
                postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
            ),
            type_=sa.JSON(), existing_nullable=True,
            **({"postgresql_using": "time_window_json::json"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "enabled", existing_type=sa.Boolean(), existing_nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    _assert_downgrade_is_safe()
    dialect = op.get_bind().dialect.name
    _downgrade_incidents()
    op.drop_table("rule_versions")
    _downgrade_rules(dialect)
