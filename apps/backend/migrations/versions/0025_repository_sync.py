"""Persist repository reconciliation progress and separate freshness from liveness."""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"


def upgrade():
    op.add_column("repository", sa.Column("sync_checkpoint", sa.JSON()))
    for column in ("sync_after", "sync_lease_until", "synced_at"):
        op.add_column("repository", sa.Column(column, sa.DateTime(timezone=True)))


def downgrade():
    for column in ("synced_at", "sync_lease_until", "sync_after", "sync_checkpoint"):
        op.drop_column("repository", column)
