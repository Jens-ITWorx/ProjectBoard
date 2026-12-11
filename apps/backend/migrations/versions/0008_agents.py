from alembic import op
import sqlalchemy as sa
revision="0008"
down_revision="0007"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("agent",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("workspace_id",sa.Uuid(),sa.ForeignKey("workspace.id"),nullable=False),sa.Column("subject",sa.String(255),nullable=False),sa.Column("permission",sa.String(16),nullable=False),sa.UniqueConstraint("workspace_id","subject"))
    op.create_table("task_lease",sa.Column("task_id",sa.Uuid(),sa.ForeignKey("task.id"),primary_key=True),sa.Column("agent_id",sa.Uuid(),sa.ForeignKey("agent.id"),nullable=False),sa.Column("token",sa.Uuid(),nullable=False),sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False))
    op.create_table("agent_event",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id"),nullable=False),sa.Column("agent_id",sa.Uuid(),sa.ForeignKey("agent.id"),nullable=False),sa.Column("task_id",sa.Uuid(),sa.ForeignKey("task.id")),sa.Column("action",sa.String(32),nullable=False),sa.Column("note",sa.Text(),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_agent_event_project_id","agent_event",["project_id"])

def downgrade():
    op.drop_table("agent_event")
    op.drop_table("task_lease")
    op.drop_table("agent")
