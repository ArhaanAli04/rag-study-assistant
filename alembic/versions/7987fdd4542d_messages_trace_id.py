"""messages trace_id

Day 24: the Langfuse trace id of the turn that produced an assistant message, so thumbs up/down can be
sent as a score on that trace. Expand-only (docs/runbooks/deploy.md, expand/contract): a nullable
column without a default, so v0.4.1's code, which never names it, keeps inserting messages after a
rollback. Existing rows stay NULL (no backfill: their traces, if any, can't be matched any more).

Revision ID: 7987fdd4542d
Revises: c9988b86e73e
Create Date: 2026-12-13 01:11:59.747569

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7987fdd4542d'
down_revision: Union[str, Sequence[str], None] = 'c9988b86e73e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('messages', sa.Column('trace_id', sa.String(length=32), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('messages', 'trace_id')
