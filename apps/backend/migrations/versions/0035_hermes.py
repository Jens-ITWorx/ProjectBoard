"""PB-2001: opt-in task label and stale-work protection."""
from alembic import op
import sqlalchemy as sa

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("task", sa.Column("hermes_auto", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("task_lease", sa.Column("claim_snapshot", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("task_lease", "claim_snapshot")
    op.drop_column("task", "hermes_auto")
