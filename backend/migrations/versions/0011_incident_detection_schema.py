"""Align incidents and detections with the operational schema.

Revision ID: 0011_incident_detection_schema
Revises: 0010_video_pipeline_constraints
Create Date: 2026-12-03
"""

from uuid import UUID, uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011_incident_detection_schema"
down_revision = "0010_video_pipeline_constraints"
branch_labels = None
depends_on = None

_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
_CHILD_TABLES = ("evidence", "incident_actions")


def _validate_data() -> None:
    bind = op.get_bind()
    orphaned_incidents = bind.execute(sa.text(
        "SELECT COUNT(*) FROM incidents "
        "LEFT JOIN sites ON sites.id = incidents.site_id WHERE sites.id IS NULL"
    )).scalar_one()
    if orphaned_incidents:
        raise RuntimeError(
            f"Cannot backfill incident organisation ownership: {orphaned_incidents} "
            "incident row(s) reference a missing site"
        )
    invalid_labels = bind.execute(sa.text(
        "SELECT COUNT(*) FROM detections WHERE label NOT IN ('person', 'vehicle', 'other')"
    )).scalar_one()
    if invalid_labels:
        raise RuntimeError(
            f"Cannot constrain detection labels: resolve {invalid_labels} unsupported "
            "detection row(s) first"
        )
    invalid_types = bind.execute(sa.text(
        "SELECT COUNT(*) FROM incidents "
        "WHERE type NOT IN ('intrusion', 'restricted_zone_intrusion')"
    )).scalar_one()
    if invalid_types:
        raise RuntimeError(
            f"Cannot constrain incident types: resolve {invalid_types} unsupported "
            "incident row(s) first"
        )


def _foreign_key_name(table: str, column: str) -> str:
    for constraint in sa.inspect(op.get_bind()).get_foreign_keys(table):
        if constraint.get("constrained_columns") == [column]:
            return constraint.get("name") or f"fk_{table}_{column}_incidents"
    raise RuntimeError(f"Expected {table}.{column} foreign key to incidents")


def _incident_id_map() -> list[tuple[str, UUID, UUID]]:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT incidents.id, incidents.site_id, sites.org_id "
        "FROM incidents JOIN sites ON sites.id = incidents.site_id"
    )).all()
    return [(row.id, uuid4(), UUID(str(row.org_id))) for row in rows]


def _add_child_uuid_columns() -> None:
    for table in _CHILD_TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("incident_id_new", sa.Uuid(), nullable=True))


def _backfill_child_ids(id_map: list[tuple[str, UUID, UUID]]) -> None:
    bind = op.get_bind()
    for table in _CHILD_TABLES:
        child = sa.table(
            table,
            sa.column("incident_id", sa.String(length=8)),
            sa.column("incident_id_new", sa.Uuid()),
        )
        for short_code, new_id, _org_id in id_map:
            bind.execute(
                child.update()
                .where(child.c.incident_id == short_code)
                .values(incident_id_new=new_id)
            )


def _replace_child_ids() -> None:
    for table in _CHILD_TABLES:
        fk_name = _foreign_key_name(table, "incident_id")
        with op.batch_alter_table(
            table, naming_convention=_NAMING_CONVENTION,
        ) as batch_op:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
            batch_op.drop_index(f"ix_{table}_incident_id")
            batch_op.drop_column("incident_id")
            batch_op.alter_column(
                "incident_id_new",
                new_column_name="incident_id",
                existing_type=sa.Uuid(),
                nullable=False,
            )
        op.create_index(f"ix_{table}_incident_id", table, ["incident_id"])


def _create_child_foreign_keys() -> None:
    for table in _CHILD_TABLES:
        with op.batch_alter_table(
            table, naming_convention=_NAMING_CONVENTION,
        ) as batch_op:
            batch_op.create_foreign_key(
                f"fk_{table}_incident_id_incidents",
                "incidents",
                ["incident_id"],
                ["id"],
            )


def _upgrade_incidents(id_map: list[tuple[str, UUID, UUID]], dialect: str) -> None:
    bind = op.get_bind()
    incidents = sa.table(
        "incidents",
        sa.column("id", sa.String(length=8)),
        sa.column("id_new", sa.Uuid()),
        sa.column("org_id", sa.Uuid()),
    )
    with op.batch_alter_table("incidents") as batch_op:
        batch_op.add_column(sa.Column("id_new", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("org_id", sa.Uuid(), nullable=True))
    for short_code, new_id, org_id in id_map:
        bind.execute(
            incidents.update()
            .where(incidents.c.id == short_code)
            .values(id_new=new_id, org_id=org_id)
        )
    bind.execute(sa.text(
        "UPDATE incidents SET type = 'restricted_zone_intrusion' WHERE type = 'intrusion'"
    ))

    related_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    op.create_table(
        "incidents_new",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("short_code", sa.String(length=8), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("video_asset_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(length=100), nullable=False),
        sa.Column(
            "priority",
            sa.Enum("high", "medium", "low", name="incident_priority",
                    native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("priority_reason", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "new", "assigned", "acknowledged", "investigating", "escalated",
                "resolved", "closed", name="incident_status", native_enum=False,
                create_constraint=True,
            ),
            server_default="new",
            nullable=False,
        ),
        sa.Column(
            "review_label",
            sa.Enum(
                "genuine", "false_positive", "duplicate", "uncertain",
                name="incident_review_label", native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_group_key", sa.String(length=255), nullable=True),
        sa.Column("related_incident_ids_json", related_type, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "type IN ('restricted_zone_intrusion')", name="ck_incidents_type"
        ),
        sa.ForeignKeyConstraint(["org_id"], ["organisations.id"]),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["video_sources.id"]),
        sa.ForeignKeyConstraint(["video_asset_id"], ["video_assets.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id", name="pk_incidents"),
    )
    json_expression = (
        "related_ids_json::jsonb" if dialect == "postgresql" else "related_ids_json"
    )
    bind.execute(sa.text(
        "INSERT INTO incidents_new "
        "(id, short_code, org_id, site_id, source_id, video_asset_id, type, priority, "
        "priority_reason, status, review_label, owner_user_id, dedupe_group_key, "
        "related_incident_ids_json, created_at, updated_at, closed_at) "
        "SELECT id_new, id, org_id, site_id, source_id, video_asset_id, "
        "CASE WHEN type = 'intrusion' THEN 'restricted_zone_intrusion' ELSE type END, "
        "priority, priority_reason, status, review_label, owner_user_id, dedupe_key, "
        f"{json_expression}, created_at, updated_at, closed_at FROM incidents"
    ))
    op.drop_table("incidents")
    op.rename_table("incidents_new", "incidents")


def _create_incident_indexes() -> None:
    op.create_index("ix_incidents_site_id", "incidents", ["site_id"])
    op.create_index("ix_incidents_source_id", "incidents", ["source_id"])
    op.create_index("ix_incidents_video_asset_id", "incidents", ["video_asset_id"])
    op.create_index("ix_incidents_owner_user_id", "incidents", ["owner_user_id"])
    op.create_index("ix_incidents_short_code", "incidents", ["short_code"], unique=True)
    op.create_index(
        "ix_incidents_dedupe_group_key", "incidents", ["dedupe_group_key"], unique=True
    )
    op.create_index(
        "ix_incidents_org_site_status", "incidents", ["org_id", "site_id", "status"]
    )
    op.create_index(
        "ix_incidents_status_priority_created",
        "incidents",
        ["status", "priority", "created_at"],
    )
    op.create_index("ix_incidents_review_label", "incidents", ["review_label"])


def _normalise_detection_boxes() -> None:
    bind = op.get_bind()
    detections = sa.table(
        "detections",
        sa.column("id", sa.Uuid()),
        sa.column("bbox_json", sa.JSON()),
    )
    updates = []
    invalid_count = 0
    for detection_id, bbox in bind.execute(
        sa.select(detections.c.id, detections.c.bbox_json)
    ):
        try:
            if all(key in bbox for key in ("x", "y", "w", "h")):
                x, y, width, height = (
                    float(bbox[key]) for key in ("x", "y", "w", "h")
                )
            elif all(key in bbox for key in ("x1", "y1", "x2", "y2")):
                x1, y1, x2, y2 = (
                    float(bbox[key]) for key in ("x1", "y1", "x2", "y2")
                )
                x, y, width, height = x1, y1, x2 - x1, y2 - y1
            elif all(key in bbox for key in ("left", "top", "width", "height")):
                x, y, width, height = (
                    float(bbox[key])
                    for key in ("left", "top", "width", "height")
                )
            else:
                invalid_count += 1
                continue
            if not (
                0 <= x < x + width <= 1
                and 0 <= y < y + height <= 1
            ):
                invalid_count += 1
                continue
            updates.append((
                detection_id,
                {"x": x, "y": y, "w": width, "h": height},
            ))
        except (TypeError, ValueError):
            invalid_count += 1
    if invalid_count:
        raise RuntimeError(
            f"Cannot normalize detection bounding boxes: resolve {invalid_count} "
            "unsupported or out-of-range row(s) first"
        )
    for detection_id, bbox in updates:
        bind.execute(
            detections.update()
            .where(detections.c.id == detection_id)
            .values(bbox_json=bbox)
        )


def _upgrade_detections(dialect: str) -> None:
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    with op.batch_alter_table("detections") as batch_op:
        batch_op.alter_column(
            "confidence", existing_type=sa.Float(), type_=sa.Numeric(),
            existing_nullable=False, nullable=True,
            **({"postgresql_using": "confidence::numeric"} if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "bbox_json", existing_type=sa.JSON(), type_=json_type,
            existing_nullable=False,
            **({"postgresql_using": "bbox_json::jsonb"} if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "frame_ts_s", existing_type=sa.Float(), type_=sa.Numeric(),
            existing_nullable=False,
            **({"postgresql_using": "frame_ts_s::numeric"} if dialect == "postgresql" else {}),
        )
        batch_op.create_check_constraint(
            "ck_detections_label",
            "label IN ('person', 'vehicle', 'other')",
        )


def upgrade() -> None:
    _validate_data()
    _normalise_detection_boxes()
    dialect = op.get_bind().dialect.name
    id_map = _incident_id_map()

    _add_child_uuid_columns()
    _backfill_child_ids(id_map)
    _replace_child_ids()
    _upgrade_incidents(id_map, dialect)
    _create_child_foreign_keys()
    _create_incident_indexes()
    _upgrade_detections(dialect)


def _downgrade_child_ids(id_map: list[tuple[str, UUID, UUID]]) -> None:
    bind = op.get_bind()
    for table in _CHILD_TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("incident_id_old", sa.String(length=8), nullable=True))
        child = sa.table(
            table,
            sa.column("incident_id", sa.Uuid()),
            sa.column("incident_id_old", sa.String(length=8)),
        )
        for short_code, new_id, _org_id in id_map:
            bind.execute(
                child.update()
                .where(child.c.incident_id == new_id)
                .values(incident_id_old=short_code)
            )
    _replace_child_ids_for_downgrade()


def _replace_child_ids_for_downgrade() -> None:
    for table in _CHILD_TABLES:
        fk_name = _foreign_key_name(table, "incident_id")
        with op.batch_alter_table(
            table, naming_convention=_NAMING_CONVENTION,
        ) as batch_op:
            batch_op.drop_constraint(fk_name, type_="foreignkey")
            batch_op.drop_index(f"ix_{table}_incident_id")
            batch_op.drop_column("incident_id")
            batch_op.alter_column(
                "incident_id_old",
                new_column_name="incident_id",
                existing_type=sa.String(length=8),
                nullable=False,
            )
        op.create_index(f"ix_{table}_incident_id", table, ["incident_id"])


def _downgrade_incidents(dialect: str) -> None:
    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE incidents SET related_incident_ids_json = '[]' "
        "WHERE related_incident_ids_json IS NULL"
    ))
    related_type = postgresql.JSON() if dialect == "postgresql" else sa.JSON()
    op.create_table(
        "incidents_old",
        sa.Column("id", sa.String(length=8), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("video_asset_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(length=100), nullable=False),
        sa.Column(
            "priority",
            sa.Enum("high", "medium", "low", name="incident_priority",
                    native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("priority_reason", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "new", "assigned", "acknowledged", "investigating", "escalated",
                "resolved", "closed", name="incident_status", native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "review_label",
            sa.Enum(
                "genuine", "false_positive", "duplicate", "uncertain",
                name="incident_review_label", native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=255), nullable=True),
        sa.Column("related_ids_json", related_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["site_id"], ["sites.id"]),
        sa.ForeignKeyConstraint(["source_id"], ["video_sources.id"]),
        sa.ForeignKeyConstraint(["video_asset_id"], ["video_assets.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    json_expression = (
        "related_incident_ids_json::json"
        if dialect == "postgresql" else "related_incident_ids_json"
    )
    bind.execute(sa.text(
        "INSERT INTO incidents_old "
        "(id, site_id, source_id, video_asset_id, type, priority, priority_reason, "
        "status, review_label, owner_user_id, dedupe_key, related_ids_json, "
        "created_at, updated_at, closed_at) "
        "SELECT short_code, site_id, source_id, video_asset_id, type, priority, "
        "priority_reason, status, review_label, owner_user_id, dedupe_group_key, "
        f"{json_expression}, created_at, updated_at, closed_at FROM incidents"
    ))
    op.drop_table("incidents")
    op.rename_table("incidents_old", "incidents")


def _create_old_incident_indexes() -> None:
    op.create_index("ix_incidents_site_id", "incidents", ["site_id"])
    op.create_index("ix_incidents_source_id", "incidents", ["source_id"])
    op.create_index("ix_incidents_video_asset_id", "incidents", ["video_asset_id"])
    op.create_index("ix_incidents_owner_user_id", "incidents", ["owner_user_id"])
    op.create_index("ix_incidents_dedupe_key", "incidents", ["dedupe_key"], unique=True)


def _downgrade_detections(dialect: str) -> None:
    json_type = postgresql.JSONB() if dialect == "postgresql" else sa.JSON()
    with op.batch_alter_table("detections") as batch_op:
        batch_op.drop_constraint("ck_detections_label", type_="check")
        batch_op.alter_column(
            "confidence", existing_type=sa.Numeric(), type_=sa.Float(),
            existing_nullable=True, nullable=False,
            **({"postgresql_using": "confidence::double precision"} if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "bbox_json", existing_type=json_type, type_=sa.JSON(),
            existing_nullable=False,
            **({"postgresql_using": "bbox_json::json"} if dialect == "postgresql" else {}),
        )
        batch_op.alter_column(
            "frame_ts_s", existing_type=sa.Numeric(), type_=sa.Float(),
            existing_nullable=False,
            **({"postgresql_using": "frame_ts_s::double precision"} if dialect == "postgresql" else {}),
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    invalid_confidence = op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM detections WHERE confidence IS NULL"
    )).scalar_one()
    if invalid_confidence:
        raise RuntimeError(
            f"Cannot restore non-null detection confidence: {invalid_confidence} "
            "row(s) have no confidence value"
        )
    id_map = [
        (row.short_code, UUID(str(row.id)), UUID(str(row.org_id)))
        for row in op.get_bind().execute(sa.text(
            "SELECT id, short_code, org_id FROM incidents"
        )).all()
    ]
    _downgrade_child_ids(id_map)
    _downgrade_incidents(dialect)
    _create_old_incident_indexes()
    _create_child_foreign_keys()
    _downgrade_detections(dialect)
