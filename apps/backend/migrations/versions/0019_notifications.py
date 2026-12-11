from alembic import op
import sqlalchemy as sa
revision="0019"
down_revision="0018"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("notification_cursor",sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id"),primary_key=True),sa.Column("subject",sa.String(255),primary_key=True),sa.Column("seen_seq",sa.BigInteger(),nullable=False))
def downgrade():
    op.drop_table("notification_cursor")
