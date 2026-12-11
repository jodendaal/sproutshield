"""add_member_location_sharing

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11 19:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | Sequence[str] | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "family_members",
        sa.Column(
            "location_sharing_mode",
            sa.String(),
            nullable=False,
            server_default="off",
        ),
    )


def downgrade() -> None:
    op.drop_column("family_members", "location_sharing_mode")
