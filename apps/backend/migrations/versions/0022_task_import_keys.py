"""Store project-scoped task import identities."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"


def upgrade():
    op.add_column("task", sa.Column("import_key", sa.String(160), nullable=True))
    op.create_unique_constraint("uq_task_project_import_key", "task", ["project_id", "import_key"])


def downgrade():
    op.drop_constraint("uq_task_project_import_key", "task", type_="unique")
    op.drop_column("task", "import_key")
