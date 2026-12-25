"""PB-2102: checklist and criteria keep their order; a worker lane can stand still."""
from alembic import op
import sqlalchemy as sa

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

ORDERED = ("checklist_item", "verification_criterion")
# Rows added without a position (the native issue worker) go to the end, like task_details.next_position.
END = "(extract(epoch from clock_timestamp()) * 1000000)::bigint"


def upgrade():
    for table in ORDERED:
        op.add_column(table, sa.Column("position", sa.BigInteger(), nullable=False, server_default="0"))
        # Existing rows keep the order they are shown in now. Without the journal triggers: numbering is not a change
        # anyone made, and one entry per row would make the issue sync push every task again.
        op.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        op.execute(f"""UPDATE {table} SET position = numbered.place FROM (
            SELECT id, row_number() OVER (PARTITION BY task_id ORDER BY id) AS place FROM {table}) AS numbered
            WHERE {table}.id = numbered.id""")  # noqa: S608 - fixed table names
        op.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
        op.alter_column(table, "position", server_default=sa.text(END))
    op.create_table(
        "worker_lane",
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspace.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("lane", sa.String(16), primary_key=True),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer()),
        sa.Column("updated_by", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("worker_lane")
    for table in ORDERED:
        op.drop_column(table, "position")
