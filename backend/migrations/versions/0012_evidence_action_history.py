"""Strengthen evidence ranges and make incident actions durable history.

Revision ID: 0012_evidence_action_history
Revises: 0011_incident_detection_schema
Create Date: 2026-12-04
"""

from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0012_evidence_action_history"
down_revision = "0011_incident_detection_schema"
branch_labels = None
depends_on = None

_ACTION_TYPES = (
    "created", "status_changed", "labeled", "assigned", "acknowledged",
    "escalated", "noted", "resolved", "exported", "viewed",
)
_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def _validate_action_types() -> None:
    allowed = ", ".join(f"'{value}'" for value in (*_ACTION_TYPES, "related_incident_linked"))
    unsupported = op.get_bind().execute(sa.text(
        f"SELECT COUNT(*) FROM incident_actions WHERE action_type NOT IN ({allowed})"
    )).scalar_one()
    if unsupported:
        raise RuntimeError(
            f"Cannot constrain incident action types: resolve {unsupported} "
            "unsupported row(s) first"
        )


def _normalise_evidence_ranges() -> None:
    bind = op.get_bind()
    evidence = sa.table(
        "evidence",
        sa.column("id", sa.Uuid()),
        sa.column("video_asset_id", sa.Uuid()),
        sa.column("clip_start_s", sa.Float()),
        sa.column("clip_end_s", sa.Float()),
    )
    assets = sa.table(
        "video_assets",
        sa.column("id", sa.Uuid()),
        sa.column("duration_s", sa.Numeric()),
    )
    rows = bind.execute(
        sa.select(
            evidence.c.id,
            evidence.c.clip_start_s,
            evidence.c.clip_end_s,
            assets.c.duration_s,
        ).select_from(evidence.join(assets, evidence.c.video_asset_id == assets.c.id))
    )
    updates = []
    invalid_count = 0
    for evidence_id, start_value, end_value, duration_value in rows:
        start = float(start_value)
        end = float(end_value)
        duration = float(duration_value) if duration_value is not None else None
        if start < 0 or end < start or (duration is not None and end > duration):
            invalid_count += 1
            continue
        if end == start:
            end = (
                min(start + 0.001, duration)
                if duration is not None else start + 0.001
            )
            if end <= start:
                invalid_count += 1
                continue
            updates.append((evidence_id, end))
    if invalid_count:
        raise RuntimeError(
            f"Cannot enforce evidence clip bounds: resolve {invalid_count} "
            "invalid or zero-duration row(s) first"
        )
    for evidence_id, end in updates:
        bind.execute(
            evidence.update()
            .where(evidence.c.id == evidence_id)
            .values(clip_end_s=end)
        )


def _incident_fk_name() -> str:
    for constraint in sa.inspect(op.get_bind()).get_foreign_keys("evidence"):
        if constraint.get("constrained_columns") == ["incident_id"]:
            return constraint.get("name") or "fk_evidence_incident_id_incidents"
    raise RuntimeError("Expected evidence.incident_id foreign key to incidents")


def _upgrade_evidence() -> None:
    fk_name = _incident_fk_name()
    with op.batch_alter_table(
        "evidence", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("ck_evidence_clip_range", type_="check")
        batch_op.drop_constraint(fk_name, type_="foreignkey")
        batch_op.alter_column(
            "clip_start_s", existing_type=sa.Float(), type_=sa.Numeric(),
            existing_nullable=False,
            **({"postgresql_using": "clip_start_s::numeric"}
               if op.get_bind().dialect.name == "postgresql" else {}),
        )
        batch_op.alter_column(
            "clip_end_s", existing_type=sa.Float(), type_=sa.Numeric(),
            existing_nullable=False,
            **({"postgresql_using": "clip_end_s::numeric"}
               if op.get_bind().dialect.name == "postgresql" else {}),
        )
        batch_op.create_check_constraint(
            "ck_evidence_clip_range", "clip_end_s > clip_start_s"
        )
        batch_op.create_foreign_key(
            "fk_evidence_incident_id_incidents", "incidents",
            ["incident_id"], ["id"], ondelete="CASCADE",
        )


def _payload_from(row) -> tuple[str, str | None, str | None, dict]:
    action_type = row.action_type
    payload = dict(row.payload_json or {})
    from_value = payload.get("from")
    to_value = payload.get("to")
    if action_type == "created":
        to_value = to_value or "new"
    elif action_type == "assigned":
        to_value = to_value or "assigned"
    elif action_type == "related_incident_linked":
        action_type = "noted"
        payload["legacy_action_type"] = "related_incident_linked"
    return (
        action_type,
        str(from_value) if from_value is not None else None,
        str(to_value) if to_value is not None else None,
        payload,
    )


def _upgrade_actions(dialect: str) -> None:
    bind = op.get_bind()
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    id_type = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        "incident_actions_new",
        sa.Column("id", id_type, primary_key=True, autoincrement=True, nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("action_type", sa.String(length=100), nullable=False),
        sa.Column("from_value", sa.Text(), nullable=True),
        sa.Column("to_value", sa.Text(), nullable=True),
        sa.Column("payload_json", json_type, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action_type IN (" + ", ".join(f"'{value}'" for value in _ACTION_TYPES) + ")",
            name="ck_incident_actions_action_type",
        ),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
    )

    old_actions = sa.table(
        "incident_actions",
        sa.column("id", sa.Uuid()),
        sa.column("incident_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action_type", sa.String(length=100)),
        sa.column("payload_json", sa.JSON()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    new_actions = sa.table(
        "incident_actions_new",
        sa.column("incident_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action_type", sa.String(length=100)),
        sa.column("from_value", sa.Text()),
        sa.column("to_value", sa.Text()),
        sa.column("payload_json", json_type),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = bind.execute(sa.select(
        old_actions.c.incident_id, old_actions.c.user_id, old_actions.c.action_type,
        old_actions.c.payload_json, old_actions.c.created_at,
    ).order_by(old_actions.c.created_at, old_actions.c.id)).all()
    migrated_rows = []
    for row in rows:
        action_type, from_value, to_value, payload = _payload_from(row)
        migrated_rows.append({
            "incident_id": row.incident_id,
            "user_id": row.user_id,
            "action_type": action_type,
            "from_value": from_value,
            "to_value": to_value,
            "payload_json": payload,
            "created_at": row.created_at,
        })
    if migrated_rows:
        bind.execute(new_actions.insert(), migrated_rows)

    op.drop_table("incident_actions")
    op.rename_table("incident_actions_new", "incident_actions")
    op.create_index(
        "ix_incident_actions_incident_created",
        "incident_actions", ["incident_id", "created_at"],
    )
    op.create_index(
        "ix_incident_actions_action_type", "incident_actions", ["action_type"]
    )
    op.create_index("ix_incident_actions_user_id", "incident_actions", ["user_id"])


def _install_action_immutability(dialect: str) -> None:
    if dialect == "sqlite":
        op.execute(
            "CREATE TRIGGER incident_actions_no_update BEFORE UPDATE ON incident_actions "
            "BEGIN SELECT RAISE(ABORT, 'incident_actions is append-only'); END"
        )
        op.execute(
            "CREATE TRIGGER incident_actions_no_delete BEFORE DELETE ON incident_actions "
            "BEGIN SELECT RAISE(ABORT, 'incident_actions is append-only'); END"
        )
    elif dialect == "postgresql":
        op.execute(
            "CREATE FUNCTION reject_incident_action_mutation() RETURNS trigger "
            "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION "
            "'incident_actions is append-only'; END; $$"
        )
        op.execute(
            "CREATE TRIGGER incident_actions_immutable BEFORE UPDATE OR DELETE "
            "ON incident_actions FOR EACH ROW EXECUTE FUNCTION "
            "reject_incident_action_mutation()"
        )


def upgrade() -> None:
    _validate_action_types()
    _normalise_evidence_ranges()
    dialect = op.get_bind().dialect.name
    _upgrade_evidence()
    _upgrade_actions(dialect)
    _install_action_immutability(dialect)


def _restore_action_payload(row) -> tuple[str, dict]:
    action_type = row.action_type
    payload = dict(row.payload_json or {})
    if payload.get("legacy_action_type") == "related_incident_linked":
        action_type = "related_incident_linked"
        payload.pop("legacy_action_type")
    if row.from_value is not None:
        payload["from"] = row.from_value
    if row.to_value is not None:
        payload["to"] = row.to_value
    return action_type, payload


def _downgrade_actions(dialect: str) -> None:
    bind = op.get_bind()
    null_users = bind.execute(sa.text(
        "SELECT COUNT(*) FROM incident_actions WHERE user_id IS NULL"
    )).scalar_one()
    if null_users:
        raise RuntimeError(
            f"Cannot restore required incident action users: {null_users} "
            "system action row(s) have no user"
        )

    json_type = sa.JSON()
    op.create_table(
        "incident_actions_old",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", sa.String(length=100), nullable=False),
        sa.Column("payload_json", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    current_actions = sa.table(
        "incident_actions",
        sa.column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite")),
        sa.column("incident_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action_type", sa.String(length=100)),
        sa.column("from_value", sa.Text()),
        sa.column("to_value", sa.Text()),
        sa.column("payload_json", sa.JSON()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    old_actions = sa.table(
        "incident_actions_old",
        sa.column("id", sa.Uuid()),
        sa.column("incident_id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("action_type", sa.String(length=100)),
        sa.column("payload_json", sa.JSON()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    rows = bind.execute(sa.select(
        current_actions.c.incident_id, current_actions.c.user_id,
        current_actions.c.action_type, current_actions.c.from_value,
        current_actions.c.to_value, current_actions.c.payload_json,
        current_actions.c.created_at,
    ).order_by(current_actions.c.created_at, current_actions.c.id)).all()
    restored_rows = []
    for row in rows:
        action_type, payload = _restore_action_payload(row)
        restored_rows.append({
            "id": uuid4(),
            "incident_id": row.incident_id,
            "user_id": row.user_id,
            "action_type": action_type,
            "payload_json": payload,
            "created_at": row.created_at,
        })
    if restored_rows:
        bind.execute(old_actions.insert(), restored_rows)

    if dialect == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS incident_actions_no_update")
        op.execute("DROP TRIGGER IF EXISTS incident_actions_no_delete")
    elif dialect == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS incident_actions_immutable ON incident_actions")
        op.execute("DROP FUNCTION IF EXISTS reject_incident_action_mutation()")
    op.drop_table("incident_actions")
    op.rename_table("incident_actions_old", "incident_actions")
    op.create_index("ix_incident_actions_incident_id", "incident_actions", ["incident_id"])
    op.create_index("ix_incident_actions_user_id", "incident_actions", ["user_id"])


def _downgrade_evidence(dialect: str) -> None:
    fk_name = _incident_fk_name()
    with op.batch_alter_table(
        "evidence", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("ck_evidence_clip_range", type_="check")
        batch_op.drop_constraint(fk_name, type_="foreignkey")
        batch_op.alter_column(
            "clip_start_s", existing_type=sa.Numeric(), type_=sa.Float(),
            existing_nullable=False,
            **({"postgresql_using": "clip_start_s::double precision"}
               if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "clip_end_s", existing_type=sa.Numeric(), type_=sa.Float(),
            existing_nullable=False,
            **({"postgresql_using": "clip_end_s::double precision"}
               if dialect == "postgresql" else {}),
        )
        batch_op.create_check_constraint(
            "ck_evidence_clip_range", "clip_end_s >= clip_start_s"
        )
        batch_op.create_foreign_key(
            "fk_evidence_incident_id_incidents", "incidents",
            ["incident_id"], ["id"],
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    _downgrade_actions(dialect)
    _downgrade_evidence(dialect)
