"""camera checks

Revision ID: a3c5e7f91b24
Revises: 91ad4b0587de
Create Date: 2026-12-21 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a3c5e7f91b24'
down_revision: Union[str, Sequence[str], None] = '91ad4b0587de'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Kamera başına açık KKD kontrolleri; mevcut kameralar `["helmet"]` alır."""
    with op.batch_alter_table('cameras', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('checks', sa.JSON(), server_default=sa.text("""'["helmet"]'"""), nullable=False)
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('cameras', schema=None) as batch_op:
        batch_op.drop_column('checks')
