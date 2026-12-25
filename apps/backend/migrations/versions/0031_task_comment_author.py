"""PB-1415: comments written in ProjectBoard keep the subject of their author, and every comment is recorded in the
change log like the other task details. The table itself comes from 0026 (Gitea issue sync)."""
from alembic import op
import sqlalchemy as sa

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("task_comment", sa.Column("author", sa.String(255), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        # pb_planning_context (0016) finds the project through task_id, which is what a comment has.
        op.execute("CREATE TRIGGER pb_context_task_comment AFTER INSERT OR UPDATE OR DELETE ON task_comment FOR EACH ROW EXECUTE FUNCTION pb_planning_context()")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER pb_context_task_comment ON task_comment")
    op.drop_column("task_comment", "author")
