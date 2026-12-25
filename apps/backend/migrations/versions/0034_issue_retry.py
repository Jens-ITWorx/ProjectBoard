"""PB-0702: defer retries of missing remote issues without losing edits."""
from alembic import op
import sqlalchemy as sa

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("task_issue_link", sa.Column("retry_after", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("task_issue_link", "retry_after")
