"""PB-2002: per-worker Hermes task mode, every unassigned task by default."""
from alembic import op
import sqlalchemy as sa

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agent", sa.Column("task_mode", sa.String(16), nullable=False, server_default="all"))


def downgrade():
    op.drop_column("agent", "task_mode")
