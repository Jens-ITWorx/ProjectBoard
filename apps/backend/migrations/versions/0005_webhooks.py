from alembic import op
import sqlalchemy as sa
revision="0005"
down_revision="0004"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("webhook_delivery",sa.Column("repository_id",sa.Uuid(),sa.ForeignKey("repository.id",ondelete="CASCADE"),primary_key=True),sa.Column("delivery_id",sa.String(100),primary_key=True),sa.Column("event",sa.String(100),nullable=False),sa.Column("received_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False))

def downgrade():
    op.drop_table("webhook_delivery")
