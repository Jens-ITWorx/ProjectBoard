from alembic import op
import sqlalchemy as sa
revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("task",sa.Column("parent_id",sa.Uuid(),nullable=True))
    op.create_foreign_key("fk_task_parent","task","task",["parent_id"],["id"])
    op.add_column("task",sa.Column("blocker",sa.String(2000),nullable=True))
    op.create_table("checklist_item",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("task_id",sa.Uuid(),sa.ForeignKey("task.id",ondelete="CASCADE"),nullable=False),sa.Column("title",sa.String(300),nullable=False),sa.Column("done",sa.Boolean(),nullable=False))
    op.create_index("ix_checklist_item_task_id","checklist_item",["task_id"])
    op.create_table("task_dependency",sa.Column("task_id",sa.Uuid(),sa.ForeignKey("task.id",ondelete="CASCADE"),primary_key=True),sa.Column("prerequisite_id",sa.Uuid(),sa.ForeignKey("task.id",ondelete="CASCADE"),primary_key=True))

def downgrade():
    op.drop_table("task_dependency")
    op.drop_table("checklist_item")
    op.drop_column("task","blocker")
    op.drop_constraint("fk_task_parent","task",type_="foreignkey")
    op.drop_column("task","parent_id")
