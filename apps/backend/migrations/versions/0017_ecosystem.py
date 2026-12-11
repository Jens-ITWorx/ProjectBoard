from alembic import op
import sqlalchemy as sa
revision="0017"
down_revision="0016"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("ecosystem_integration",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id"),nullable=False),sa.Column("source",sa.String(32),nullable=False),sa.Column("enabled",sa.Boolean(),nullable=False),sa.UniqueConstraint("project_id","source"))
    op.create_table("ecosystem_event",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("integration_id",sa.Uuid(),sa.ForeignKey("ecosystem_integration.id"),nullable=False),sa.Column("external_id",sa.String(200),nullable=False),sa.Column("kind",sa.String(64),nullable=False),sa.Column("payload",sa.JSON(),nullable=False),sa.Column("state",sa.String(20),nullable=False),sa.Column("attempts",sa.Integer(),nullable=False),sa.Column("received_at",sa.DateTime(timezone=True),nullable=False),sa.Column("next_attempt",sa.DateTime(timezone=True),nullable=False),sa.Column("error",sa.Text()),sa.UniqueConstraint("integration_id","external_id"))
    op.create_index("ix_ecosystem_event_queue","ecosystem_event",["state","next_attempt"])

def downgrade():
    op.drop_table("ecosystem_event")
    op.drop_table("ecosystem_integration")
