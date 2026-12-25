"""Hermes execution control: durable requests and independent executor receipts."""
from alembic import op
import sqlalchemy as sa

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "hermes_execution",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repository_id", sa.Uuid(), sa.ForeignKey("repository.id"), nullable=False),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("agent.id"), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        sa.Column("claim_snapshot", sa.String(64), nullable=False),
        sa.Column("scope_digest", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("lane", sa.String(16), nullable=False),
        sa.Column("policy_revision", sa.Integer()),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lost_leases", sa.Integer(), nullable=False),
        sa.Column("retry_after", sa.DateTime(timezone=True)),
        sa.Column("executor_id", sa.Uuid(), sa.ForeignKey("agent.id")),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("receipt", sa.JSON()),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("agent.id")),
        sa.Column("review_decision", sa.String(32)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_snapshot", sa.String(64)),
        sa.Column("failure_category", sa.String(32)),
        sa.Column("failure_detail", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hermes_execution_task_created", "hermes_execution", ["task_id", "created_at"])
    op.create_index("ix_hermes_execution_project_state", "hermes_execution", ["project_id", "state"])


def downgrade():
    op.drop_index("ix_hermes_execution_project_state", table_name="hermes_execution")
    op.drop_index("ix_hermes_execution_task_created", table_name="hermes_execution")
    op.drop_table("hermes_execution")
