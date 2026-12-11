from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("workspace", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("name", sa.String(200), nullable=False))
    op.create_table("membership", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspace.id", ondelete="CASCADE"), nullable=False), sa.Column("subject", sa.String(255), nullable=False), sa.Column("role", sa.String(32), nullable=False), sa.UniqueConstraint("workspace_id", "subject"))

def downgrade():
    op.drop_table("membership")
    op.drop_table("workspace")
