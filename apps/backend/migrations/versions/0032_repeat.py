"""PB-1604: one rule and at most one successor per occurrence."""
from alembic import op
import sqlalchemy as sa

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "task_repeat",
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("task.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("frequency", sa.String(12), nullable=False),
        sa.Column("successor", sa.Uuid(), sa.ForeignKey("task.id")),
        sa.Column("anchor_day", sa.Integer()),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE TRIGGER pb_context_task_repeat AFTER INSERT OR UPDATE OR DELETE ON task_repeat FOR EACH ROW EXECUTE FUNCTION pb_planning_context()")


def downgrade():
    op.drop_table("task_repeat")
