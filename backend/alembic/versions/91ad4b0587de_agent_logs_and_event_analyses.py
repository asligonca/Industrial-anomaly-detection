"""agent_logs and event_analyses

Revision ID: 91ad4b0587de
Revises: 7d3f1a9c4b2e
Create Date: 2026-12-03 06:43:42.962463

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '91ad4b0587de'
down_revision: Union[str, Sequence[str], None] = '7d3f1a9c4b2e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Asistan soru kayıtları ve olay başına tek ajan analizi."""
    op.create_table('agent_logs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('query', sa.Text(), nullable=False),
    sa.Column('response', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_agent_logs_user_id_users')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agent_logs'))
    )
    with op.batch_alter_table('agent_logs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_agent_logs_user_id'), ['user_id'], unique=False)

    op.create_table('event_analyses',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('event_id', sa.Integer(), nullable=False),
    sa.Column('steps', sa.JSON(), nullable=False),
    sa.Column('total_ms', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=False),
    sa.ForeignKeyConstraint(['event_id'], ['anomaly_events.id'], name=op.f('fk_event_analyses_event_id_anomaly_events')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_event_analyses')),
    sa.UniqueConstraint('event_id', name=op.f('uq_event_analyses_event_id'))
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('event_analyses')
    with op.batch_alter_table('agent_logs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_logs_user_id'))

    op.drop_table('agent_logs')
