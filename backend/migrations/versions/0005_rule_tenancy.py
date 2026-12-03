"""Scope rules to an organisation.

Revision ID: 0005_rule_tenancy
Revises: 0004_private_evidence
Create Date: 2026-12-03
"""

from alembic import op
import sqlalchemy as sa

revision = "0005_rule_tenancy"
down_revision = "0004_private_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("rules", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("org_id", sa.Uuid(), nullable=True))
        batch_op.create_foreign_key("fk_rules_org_id_organisations", "organisations", ["org_id"], ["id"])
        batch_op.create_index("ix_rules_org_id", ["org_id"])
    op.execute(
        "UPDATE rules SET org_id = (SELECT sites.org_id FROM sites WHERE sites.id = rules.site_id) "
        "WHERE site_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("rules", recreate="always") as batch_op:
        batch_op.drop_index("ix_rules_org_id")
        batch_op.drop_constraint("fk_rules_org_id_organisations", type_="foreignkey")
        batch_op.drop_column("org_id")
