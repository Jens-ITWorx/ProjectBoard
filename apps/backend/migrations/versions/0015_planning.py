from alembic import op
import sqlalchemy as sa
revision="0015"
down_revision="0014"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("milestone",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id"),nullable=False),sa.Column("name",sa.String(200),nullable=False),sa.Column("due_date",sa.Date()))
    op.create_index("ix_milestone_project_id","milestone",["project_id"])
    op.create_table("task_plan",sa.Column("task_id",sa.Uuid(),sa.ForeignKey("task.id"),primary_key=True),sa.Column("assignee",sa.String(255)),sa.Column("due_date",sa.Date()),sa.Column("milestone_id",sa.Uuid(),sa.ForeignKey("milestone.id")))
    op.create_table("saved_view",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("workspace_id",sa.Uuid(),sa.ForeignKey("workspace.id"),nullable=False),sa.Column("subject",sa.String(255),nullable=False),sa.Column("name",sa.String(200),nullable=False),sa.Column("filters",sa.JSON(),nullable=False),sa.UniqueConstraint("workspace_id","subject","name"))
    op.create_table("task_template",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("workspace_id",sa.Uuid(),sa.ForeignKey("workspace.id"),nullable=False),sa.Column("name",sa.String(200),nullable=False),sa.Column("tasks",sa.JSON(),nullable=False))

def downgrade():
    for table in ("task_template","saved_view","task_plan","milestone"): op.drop_table(table)
