"""PB-1403: reviews by the submitter themself, allowed only when nobody else can review, are recorded as such."""
from alembic import op
import sqlalchemy as sa

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("verification_review", sa.Column("self_review", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column("verification_review", "self_review")
