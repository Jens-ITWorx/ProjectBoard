"""Allow explicitly project-scoped agent grants."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"


def upgrade():
    op.add_column("agent", sa.Column("project_ids", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("agent", sa.Column("managed_membership", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade():
    active_grant = op.get_bind().execute(sa.text(
        "SELECT 1 FROM agent WHERE project_ids IS NOT NULL OR managed_membership LIMIT 1"
    )).scalar()
    if active_grant is not None:
        raise RuntimeError("Remove project-scoped access safely before downgrading the agent schema")
    op.drop_column("agent", "managed_membership")
    op.drop_column("agent", "project_ids")
