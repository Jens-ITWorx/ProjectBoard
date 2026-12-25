"""PB-1302: who changed what, and readable names for members and agents."""
from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade():
    # The default reads a transaction-local setting the app sets per request (database._record_actor), so the
    # existing change-log triggers record the actor without being rewritten. Older rows keep NULL.
    op.add_column("context_change", sa.Column("actor", sa.String(255), nullable=True, server_default=sa.text("nullif(current_setting('projectboard.actor', true), '')")))
    # Activity compares each change with the previous snapshot of the same row.
    op.execute("CREATE INDEX ix_context_change_row ON context_change (project_id, entity, (coalesce(record->>'id', record->>'task_id')), seq)")
    op.add_column("membership", sa.Column("display_name", sa.String(255), nullable=True))
    op.add_column("agent", sa.Column("name", sa.String(100), nullable=True))


def downgrade():
    op.drop_column("agent", "name")
    op.drop_column("membership", "display_name")
    op.execute("DROP INDEX ix_context_change_row")
    op.drop_column("context_change", "actor")
