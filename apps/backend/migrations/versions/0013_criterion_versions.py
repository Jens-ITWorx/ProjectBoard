from alembic import op
import sqlalchemy as sa
revision="0013"
down_revision="0012"
branch_labels=None
depends_on=None

def upgrade():
    op.add_column("verification_criterion",sa.Column("supersedes_id",sa.Uuid(),sa.ForeignKey("verification_criterion.id"),nullable=True))
    op.add_column("verification_criterion",sa.Column("active",sa.Boolean(),nullable=False,server_default=sa.true()))

def downgrade():
    op.drop_column("verification_criterion","active")
    op.drop_column("verification_criterion","supersedes_id")
