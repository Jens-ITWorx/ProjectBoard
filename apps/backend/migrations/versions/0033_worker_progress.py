"""PB-0702: resumable issue scans and worker queue indexes."""
from alembic import op
import sqlalchemy as sa

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("issue_sync", sa.Column("resume", sa.JSON(), nullable=True))
    # Refuse schema drift rather than dropping an index with different keys.
    # Run the same precondition at execution time for offline SQL and online upgrades.
    op.execute("""
        DO $guard$
        BEGIN
            IF (SELECT count(*) FROM pg_catalog.pg_index i
                JOIN pg_catalog.pg_class c ON c.oid = i.indexrelid
                JOIN pg_catalog.pg_am am ON am.oid = c.relam
                WHERE i.indrelid = 'context_change'::regclass
                  AND c.relname IN ('ix_context_change_project_seq', 'ix_context_project_seq')
                  AND pg_catalog.pg_table_is_visible(c.oid)
                  AND i.indisvalid AND i.indisready AND NOT i.indisunique
                  AND i.indpred IS NULL AND i.indnatts = 2 AND i.indnkeyatts = 2
                  AND am.amname = 'btree'
                  AND pg_catalog.pg_get_indexdef(c.oid, 1, false) = 'project_id'
                  AND pg_catalog.pg_get_indexdef(c.oid, 2, false) = 'seq'
                  AND i.indoption[0] = 0 AND i.indoption[1] = 0) <> 2 THEN
                RAISE EXCEPTION 'Unexpected context index definition';
            END IF;
        END $guard$
    """)
    op.drop_index("ix_context_project_seq", table_name="context_change")
    op.execute("""CREATE FUNCTION pb_wake_events() RETURNS trigger LANGUAGE plpgsql AS $$
                  BEGIN PERFORM pg_notify('pb_events_ready', ''); RETURN NULL; END $$""")
    op.execute("""CREATE TRIGGER pb_event_insert AFTER INSERT ON ecosystem_event
                  FOR EACH STATEMENT EXECUTE FUNCTION pb_wake_events()""")
    op.execute("""CREATE TRIGGER pb_event_replay AFTER UPDATE OF state ON ecosystem_event
                  FOR EACH ROW WHEN (NEW.state = 'pending' AND OLD.state <> 'pending')
                  EXECUTE FUNCTION pb_wake_events()""")
    op.create_index("ix_pending_webhook_cutoff", "webhook_delivery", ["repository_id", "received_at"],
                    postgresql_where=sa.text("NOT processed"))
    op.create_index("ix_due_issue_scan", "issue_sync", [sa.text("sync_after NULLS FIRST"), "project_id"])
    op.create_index("ix_due_repository_scan", "repository",
                    ["provider", "instance", sa.text("sync_after NULLS FIRST"), "id"])


def downgrade():
    op.execute("DROP TRIGGER pb_event_replay ON ecosystem_event")
    op.execute("DROP TRIGGER pb_event_insert ON ecosystem_event")
    op.execute("DROP FUNCTION pb_wake_events()")
    op.drop_index("ix_due_repository_scan", table_name="repository")
    op.drop_index("ix_due_issue_scan", table_name="issue_sync")
    op.drop_index("ix_pending_webhook_cutoff", table_name="webhook_delivery")
    op.create_index("ix_context_project_seq", "context_change", ["project_id", "seq"])
    op.drop_column("issue_sync", "resume")
