"""location_history_and_settings

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-09 16:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("families", schema=None) as batch_op:
        batch_op.add_column(sa.Column("location_history_retention_days", sa.Integer(), nullable=True))

    with op.batch_alter_table("policies", schema=None) as batch_op:
        batch_op.add_column(sa.Column("location_settings", sa.JSON(), nullable=True))

    with op.batch_alter_table("locations", schema=None) as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("precision", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("accuracy_meters", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("place_name", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("note", sa.String(), nullable=True))

    op.create_index("ix_locations_device_timestamp", "locations", ["device_id", "timestamp"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_locations_device_timestamp", table_name="locations")

    with op.batch_alter_table("locations", schema=None) as batch_op:
        batch_op.drop_column("note")
        batch_op.drop_column("place_name")
        batch_op.drop_column("accuracy_meters")
        batch_op.drop_column("precision")
        batch_op.drop_column("source")

    with op.batch_alter_table("policies", schema=None) as batch_op:
        batch_op.drop_column("location_settings")

    with op.batch_alter_table("families", schema=None) as batch_op:
        batch_op.drop_column("location_history_retention_days")
