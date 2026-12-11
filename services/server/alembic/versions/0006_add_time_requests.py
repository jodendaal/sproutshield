"""add_time_requests

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10 19:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "time_requests",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("device_id", sa.String(), nullable=False),
        sa.Column("family_id", sa.String(), nullable=False),
        sa.Column("scope", sa.String(), nullable=False, server_default="device"),
        sa.Column("target", sa.String(), nullable=True),
        sa.Column("requested_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("granted_minutes", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("parent_note", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_by_user_id", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_time_requests_device_id", "time_requests", ["device_id"], unique=False)
    op.create_index("ix_time_requests_family_id", "time_requests", ["family_id"], unique=False)
    op.create_index(
        "ix_time_requests_family_status",
        "time_requests",
        ["family_id", "status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_time_requests_family_status", table_name="time_requests")
    op.drop_index("ix_time_requests_family_id", table_name="time_requests")
    op.drop_index("ix_time_requests_device_id", table_name="time_requests")
    op.drop_table("time_requests")
