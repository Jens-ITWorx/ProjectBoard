"""PB-2104: why a repository sync failed, and no more indexes that another index already covers."""
from alembic import op
import sqlalchemy as sa

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("repository", sa.Column("last_error", sa.String(200), nullable=True))
    op.add_column("repository", sa.Column("last_error_status", sa.Integer(), nullable=True))
    op.add_column("repository", sa.Column("sync_failures", sa.Integer(), nullable=False, server_default="0"))
    # Deleting journal rows checks this foreign key once per row.
    op.create_index("ix_notification_read_seq", "notification_read", ["seq"])
    # Both are a prefix of an index from 0021: (project_id, status, board_position) and (integration_id, started_at).
    op.drop_index("ix_task_project_status", table_name="task")
    op.drop_index("ix_ecosystem_sync_run_integration_id", table_name="ecosystem_sync_run")
    # History that already exists is not touched here. Removing it is an operator decision (see retention.py).


def downgrade():
    op.create_index("ix_ecosystem_sync_run_integration_id", "ecosystem_sync_run", ["integration_id"])
    op.create_index("ix_task_project_status", "task", ["project_id", "status"])
    op.drop_index("ix_notification_read_seq", table_name="notification_read")
    op.drop_column("repository", "sync_failures")
    op.drop_column("repository", "last_error_status")
    op.drop_column("repository", "last_error")
