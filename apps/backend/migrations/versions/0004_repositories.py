from alembic import op
import sqlalchemy as sa
revision="0004"
down_revision="0003"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("repository",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("workspace_id",sa.Uuid(),sa.ForeignKey("workspace.id"),nullable=False),sa.Column("provider",sa.String(32),nullable=False),sa.Column("instance",sa.String(500),nullable=False),sa.Column("external_id",sa.String(100),nullable=False),sa.Column("full_name",sa.String(500),nullable=False),sa.Column("default_branch",sa.String(255),nullable=False),sa.Column("private",sa.Boolean(),nullable=False),sa.UniqueConstraint("workspace_id","provider","instance","external_id"))
    op.create_index("ix_repository_workspace_id","repository",["workspace_id"])
    op.create_table("project_repository",sa.Column("project_id",sa.Uuid(),sa.ForeignKey("project.id",ondelete="CASCADE"),primary_key=True),sa.Column("repository_id",sa.Uuid(),sa.ForeignKey("repository.id",ondelete="CASCADE"),primary_key=True))

def downgrade():
    op.drop_table("project_repository")
    op.drop_table("repository")
