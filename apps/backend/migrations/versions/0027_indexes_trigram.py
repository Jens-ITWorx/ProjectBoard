"""PB-1201: indexes for planning, subtask and prerequisite checks and membership lookups; pg_trgm search indexes."""
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

BTREE = [
    ("ix_task_plan_assignee", "task_plan", ["assignee"]),
    ("ix_task_parent_id", "task", ["parent_id"]),
    ("ix_task_dependency_prerequisite_id", "task_dependency", ["prerequisite_id"]),
    ("ix_task_project_status", "task", ["project_id", "status"]),
    ("ix_membership_subject", "membership", ["subject"]),
]
# ILIKE '%q%' can use a trigram GIN index; a b-tree cannot.
TRIGRAM = [
    ("ix_task_title_trgm", "task", "title"),
    ("ix_task_description_trgm", "task", "description"),
    ("ix_project_name_trgm", "project", "name"),
    ("ix_repository_full_name_trgm", "repository", "full_name"),
]


def upgrade():
    for name, table, columns in BTREE:
        op.create_index(name, table, columns)
    if op.get_bind().dialect.name == "postgresql":
        # pg_trgm is a trusted extension (PostgreSQL 13+): the database owner may create it.
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        for name, table, column in TRIGRAM:
            op.create_index(name, table, [column], postgresql_using="gin", postgresql_ops={column: "gin_trgm_ops"})


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        for name, table, _ in reversed(TRIGRAM):
            op.drop_index(name, table_name=table)
        # The extension stays: other objects may rely on it, and leaving it installed is harmless.
    for name, table, _ in reversed(BTREE):
        op.drop_index(name, table_name=table)
