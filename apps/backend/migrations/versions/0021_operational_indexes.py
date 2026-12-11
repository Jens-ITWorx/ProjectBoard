from alembic import op
revision="0021"
down_revision="0020"
branch_labels=None
depends_on=None
def upgrade():
    op.create_index("ix_task_project_status_position","task",["project_id","status","board_position"])
    op.create_index("ix_context_project_seq","context_change",["project_id","seq"])
    op.create_index("ix_sync_run_integration_started","ecosystem_sync_run",["integration_id","started_at"])
def downgrade():
    op.drop_index("ix_sync_run_integration_started",table_name="ecosystem_sync_run")
    op.drop_index("ix_context_project_seq",table_name="context_change")
    op.drop_index("ix_task_project_status_position",table_name="task")
