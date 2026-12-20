"""change history: target snapshots and change events

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('target_snapshots',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('snapshot_date', sa.Date(), nullable=False),
    sa.Column('synced_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('provider', sa.String(length=32), nullable=False),
    sa.Column('account_id', sa.String(length=64), nullable=False),
    sa.Column('campaign_id', sa.String(length=64), nullable=False),
    sa.Column('ad_group_id', sa.String(length=64), nullable=False),
    sa.Column('target_id', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('text', sa.String(length=255), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('bid_amount', sa.Numeric(precision=14, scale=4), nullable=True),
    sa.Column('bid_currency', sa.String(length=3), nullable=True),
    sa.Column('bid_is_default', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('provider', 'account_id', 'target_id', 'snapshot_date', name='uq_target_snapshot_day')
    )
    op.create_index('ix_target_snapshots_account_day', 'target_snapshots', ['account_id', 'snapshot_date'], unique=False)
    op.create_table('change_events',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('provider', sa.String(length=32), nullable=False),
    sa.Column('account_id', sa.String(length=64), nullable=False),
    sa.Column('campaign_id', sa.String(length=64), nullable=False),
    sa.Column('campaign_name', sa.String(length=255), nullable=False),
    sa.Column('subject', sa.String(length=32), nullable=False),
    sa.Column('target_id', sa.String(length=64), nullable=True),
    sa.Column('target_text', sa.String(length=255), nullable=True),
    sa.Column('old_value', sa.String(length=64), nullable=False),
    sa.Column('new_value', sa.String(length=64), nullable=False),
    sa.Column('currency', sa.String(length=3), nullable=True),
    sa.Column('detected_on', sa.Date(), nullable=False),
    sa.Column('previous_snapshot_on', sa.Date(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_change_events_account_day', 'change_events', ['account_id', 'detected_on'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_change_events_account_day', table_name='change_events')
    op.drop_table('change_events')
    op.drop_index('ix_target_snapshots_account_day', table_name='target_snapshots')
    op.drop_table('target_snapshots')
