"""anomaly_events.event_id

Revision ID: 7d3f1a9c4b2e
Revises: 2c64884ec177
Create Date: 2026-12-01 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '7d3f1a9c4b2e'
down_revision: Union[str, Sequence[str], None] = '2c64884ec177'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Dedektörün olay kimliği: aynı olay tekrar gelirse ikinci kayıt açılmaz."""
    with op.batch_alter_table('anomaly_events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('event_id', sa.String(length=36), nullable=True))
        batch_op.create_index(batch_op.f('ix_anomaly_events_event_id'), ['event_id'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('anomaly_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_anomaly_events_event_id'))
        batch_op.drop_column('event_id')
