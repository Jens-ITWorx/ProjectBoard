from alembic import op
import sqlalchemy as sa
revision="0006"
down_revision="0005"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("repository_activity",sa.Column("repository_id",sa.Uuid(),sa.ForeignKey("repository.id",ondelete="CASCADE"),primary_key=True),sa.Column("kind",sa.String(32),primary_key=True),sa.Column("external_id",sa.String(100),primary_key=True),sa.Column("title",sa.Text(),nullable=False),sa.Column("state",sa.String(32),nullable=False))

def downgrade():
    op.drop_table("repository_activity")
