from alembic import op
import sqlalchemy as sa
revision="0014"
down_revision="0013"
branch_labels=None
depends_on=None

def upgrade():
    op.add_column("verification_evidence",sa.Column("attestation",sa.JSON(),nullable=True))

def downgrade():
    op.drop_column("verification_evidence","attestation")
