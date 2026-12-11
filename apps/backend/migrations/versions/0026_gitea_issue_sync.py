"""Link tasks to Gitea issues and keep a comment outbox for issue-linked tasks."""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"


def upgrade():
    op.create_table(
        "issue_sync",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("project.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("repository_id", sa.Uuid(), sa.ForeignKey("repository.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("enabled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("cursor", sa.BigInteger()),
        sa.Column("since", sa.DateTime(timezone=True)),
        sa.Column("sync_after", sa.DateTime(timezone=True)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("synced_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(300)),
    )
    op.create_table(
        "task_issue_link",
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("repository_id", sa.Uuid(), sa.ForeignKey("repository.id", ondelete="CASCADE"), nullable=False),
        sa.Column("issue_number", sa.Integer()),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("snapshot", sa.JSON()),
        sa.Column("last_error", sa.String(300)),
        sa.Column("synced_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("repository_id", "issue_number", name="uq_task_issue_link_issue"),
    )
    op.create_index("ix_task_issue_link_repository_id", "task_issue_link", ["repository_id"])
    op.create_table(
        "task_comment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_kind", sa.String(16), nullable=False),
        sa.Column("author_name", sa.String(100)),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("issue_state", sa.String(16)),
        sa.Column("issue_comment_id", sa.BigInteger(), unique=True),
    )
    op.create_index("ix_task_comment_task_id", "task_comment", ["task_id"])
    op.create_index("ix_task_comment_issue_state", "task_comment", ["issue_state"])


def downgrade():
    op.drop_index("ix_task_comment_issue_state", "task_comment")
    op.drop_index("ix_task_comment_task_id", "task_comment")
    op.drop_table("task_comment")
    op.drop_index("ix_task_issue_link_repository_id", "task_issue_link")
    op.drop_table("task_issue_link")
    op.drop_table("issue_sync")
