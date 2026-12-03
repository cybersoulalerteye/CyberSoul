"""Align core identity and site constraints with the database specification.

Revision ID: 0009_core_identity_schema
Revises: 0008_timestamp_conventions
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0009_core_identity_schema"
down_revision = "0008_timestamp_conventions"
branch_labels = None
depends_on = None

_NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
}


def _named_constraint(table: str, kind: str, columns: list[str]) -> str | None:
    inspector = sa.inspect(op.get_bind())
    constraints = (
        inspector.get_unique_constraints(table)
        if kind == "unique"
        else inspector.get_foreign_keys(table)
    )
    for constraint in constraints:
        if constraint.get("column_names", constraint.get("constrained_columns")) == columns:
            return constraint.get("name")
    return None


def _validate_unique_key_data() -> None:
    checks = (
        (
            "case-insensitive user email",
            "SELECT COUNT(*) FROM ("
            "SELECT org_id FROM users GROUP BY org_id, lower(email) "
            "HAVING COUNT(*) > 1"
            ") AS duplicates",
        ),
        (
            "organisation/site name",
            "SELECT COUNT(*) FROM ("
            "SELECT org_id FROM sites GROUP BY org_id, name "
            "HAVING COUNT(*) > 1"
            ") AS duplicates",
        ),
    )
    bind = op.get_bind()
    for label, statement in checks:
        duplicate_groups = bind.execute(sa.text(statement)).scalar_one()
        if duplicate_groups:
            raise RuntimeError(
                f"Cannot apply core identity constraints: resolve {duplicate_groups} "
                f"duplicate {label} group(s) first"
            )


def upgrade() -> None:
    _validate_unique_key_data()

    email_constraint = _named_constraint("users", "unique", ["email"])
    with op.batch_alter_table(
        "users", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint(email_constraint or "uq_users_email", type_="unique")
        batch_op.alter_column(
            "is_active",
            existing_type=sa.Boolean(),
            existing_nullable=False,
            server_default=sa.true(),
        )

    op.create_index(
        "uq_users_org_lower_email",
        "users",
        ["org_id", sa.text("lower(email)")],
        unique=True,
    )
    op.create_index("ix_users_role", "users", ["role"])

    with op.batch_alter_table(
        "sites", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.create_unique_constraint("uq_sites_org_name", ["org_id", "name"])
        batch_op.alter_column(
            "timezone",
            existing_type=sa.String(length=80),
            existing_nullable=False,
            server_default="Asia/Kolkata",
        )

    user_fk = _named_constraint("user_sites", "foreignkey", ["user_id"])
    site_fk = _named_constraint("user_sites", "foreignkey", ["site_id"])
    with op.batch_alter_table(
        "user_sites", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint(user_fk or "fk_user_sites_user_id_users", type_="foreignkey")
        batch_op.drop_constraint(site_fk or "fk_user_sites_site_id_sites", type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_user_sites_user_id_users", "users", ["user_id"], ["id"], ondelete="CASCADE"
        )
        batch_op.create_foreign_key(
            "fk_user_sites_site_id_sites", "sites", ["site_id"], ["id"], ondelete="CASCADE"
        )


def downgrade() -> None:
    bind = op.get_bind()
    duplicate_email = bind.execute(sa.text(
        "SELECT email FROM users GROUP BY email HAVING COUNT(*) > 1 LIMIT 1"
    )).first()
    if duplicate_email:
        raise RuntimeError(
            "Cannot restore globally unique user emails while duplicate emails exist"
        )

    op.drop_index("ix_users_role", table_name="users")
    op.drop_index("uq_users_org_lower_email", table_name="users")

    user_fk = _named_constraint("user_sites", "foreignkey", ["user_id"])
    site_fk = _named_constraint("user_sites", "foreignkey", ["site_id"])
    with op.batch_alter_table(
        "user_sites", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint(user_fk or "fk_user_sites_user_id_users", type_="foreignkey")
        batch_op.drop_constraint(site_fk or "fk_user_sites_site_id_sites", type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_user_sites_user_id_users", "users", ["user_id"], ["id"]
        )
        batch_op.create_foreign_key(
            "fk_user_sites_site_id_sites", "sites", ["site_id"], ["id"]
        )

    with op.batch_alter_table(
        "sites", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.drop_constraint("uq_sites_org_name", type_="unique")
        batch_op.alter_column(
            "timezone",
            existing_type=sa.String(length=80),
            existing_nullable=False,
            server_default=None,
        )

    with op.batch_alter_table(
        "users", naming_convention=_NAMING_CONVENTION,
    ) as batch_op:
        batch_op.alter_column(
            "is_active",
            existing_type=sa.Boolean(),
            existing_nullable=False,
            server_default=None,
        )
        batch_op.create_unique_constraint("uq_users_email", ["email"])
