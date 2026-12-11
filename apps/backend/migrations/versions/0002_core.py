from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("project", sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("workspace_id",sa.Uuid(),sa.ForeignKey("workspace.id"),nullable=False),sa.Column("key",sa.String(12),nullable=False),sa.Column("name",sa.String(200),nullable=False),sa.Column("description",sa.Text(),nullable=False),sa.Column("status",sa.String(32),nullable=False),sa.Column("next_task_number",sa.Integer(),nullable=False),sa.UniqueConstraint("workspace_id","key"))
    op.create_index("ix_project_workspace_id","project",["workspace_id"])
    op.create_table("task",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id"),nullable=False),sa.Column("number",sa.Integer(),nullable=False),sa.Column("title",sa.String(300),nullable=False),sa.Column("description",sa.Text(),nullable=False),sa.Column("status",sa.String(32),nullable=False),sa.Column("priority",sa.String(16),nullable=False),sa.UniqueConstraint("project_id","number"))
    op.create_index("ix_task_project_id","task",["project_id"])

def downgrade():
    op.drop_table("task")
    op.drop_table("project")
