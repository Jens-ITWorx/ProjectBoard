from alembic import op
import sqlalchemy as sa
revision="0018"
down_revision="0017"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("ecosystem_sync_run",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("integration_id",sa.Uuid(),sa.ForeignKey("ecosystem_integration.id"),nullable=False),sa.Column("started_at",sa.DateTime(timezone=True),nullable=False),sa.Column("finished_at",sa.DateTime(timezone=True),nullable=False),sa.Column("state",sa.String(20),nullable=False),sa.Column("accepted",sa.Integer(),nullable=False))
    op.create_index("ix_ecosystem_sync_run_integration_id","ecosystem_sync_run",["integration_id"])

def downgrade():
    op.drop_table("ecosystem_sync_run")
