"""Add durable recurring template schedules."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"


def upgrade():
    op.create_table(
        "recurring_schedule",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("project.id"), nullable=False),
        sa.Column("template_id", sa.Uuid(), sa.ForeignKey("task_template.id"), nullable=False),
        sa.Column("interval_days", sa.Integer(), nullable=False),
        sa.Column("next_due", sa.Date(), nullable=False),
        sa.CheckConstraint("interval_days BETWEEN 1 AND 365", name="ck_recurring_interval_days"),
        sa.UniqueConstraint("project_id", "template_id", name="uq_recurring_project_template"),
    )
    op.create_index("ix_recurring_schedule_next_due", "recurring_schedule", ["next_due"])
    op.create_index("ix_recurring_schedule_template_id", "recurring_schedule", ["template_id"])


def downgrade():
    op.drop_table("recurring_schedule")
