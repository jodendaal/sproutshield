"""app_inventory

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: str | Sequence[str] | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'app_inventory',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('device_id', sa.String(), nullable=False),
        sa.Column('identifier', sa.String(), nullable=False),
        sa.Column('display_name', sa.String(), nullable=False),
        sa.Column('platform', sa.String(), nullable=False),
        sa.Column('source', sa.String(), nullable=False),
        sa.Column('category', sa.String(), nullable=True),
        sa.Column('first_seen_at', sa.DateTime(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.Column('report_count', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['device_id'], ['devices.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_app_inventory')),
    )
    with op.batch_alter_table('app_inventory', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_app_inventory_device_id'), ['device_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('app_inventory', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_app_inventory_device_id'))
    op.drop_table('app_inventory')
