from alembic import op
import sqlalchemy as sa
revision="0007"
down_revision="0006"
branch_labels=None
depends_on=None

def upgrade():
    op.add_column("webhook_delivery",sa.Column("processed",sa.Boolean(),nullable=False,server_default=sa.false()))

def downgrade():
    op.drop_column("webhook_delivery","processed")
