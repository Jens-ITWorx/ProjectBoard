from alembic import op
import sqlalchemy as sa
revision="0020"
down_revision="0019"
branch_labels=None
depends_on=None
def upgrade():
    op.add_column("task",sa.Column("board_position",sa.BigInteger(),nullable=True))
    op.add_column("context_change",sa.Column("recorded_at",sa.DateTime(timezone=True),nullable=True,server_default=sa.func.now()))
    op.create_table("notification_read",sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id"),primary_key=True),sa.Column("subject",sa.String(255),primary_key=True),sa.Column("seq",sa.BigInteger(),sa.ForeignKey("context_change.seq"),primary_key=True))
def downgrade():
    op.drop_table("notification_read")
    op.drop_column("context_change","recorded_at")
    op.drop_column("task","board_position")
