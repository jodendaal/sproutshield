"""add_family_places

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08 10:58:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "family_places",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("family_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("radius_meters", sa.Float(), nullable=False),
        sa.Column("notify_on_enter", sa.Boolean(), nullable=False),
        sa.Column("notify_on_exit", sa.Boolean(), nullable=False),
        sa.Column("apply_to_all_mobile", sa.Boolean(), nullable=False),
        sa.Column("device_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["family_id"],
            ["families.id"],
            name=op.f("fk_family_places_family_id_families"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_family_places")),
    )
    op.create_index(
        op.f("ix_family_places_family_id"),
        "family_places",
        ["family_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_family_places_family_id"), table_name="family_places")
    op.drop_table("family_places")
