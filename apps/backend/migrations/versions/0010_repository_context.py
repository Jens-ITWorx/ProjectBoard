from alembic import op
revision="0010"
down_revision="0009"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE FUNCTION pb_repository_context() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE rowdata jsonb; pid uuid;
    BEGIN
      rowdata := CASE WHEN TG_OP='DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
      FOR pid IN SELECT project_id FROM project_repository WHERE repository_id=(rowdata->>'repository_id')::uuid ORDER BY project_id LOOP
        PERFORM pg_advisory_xact_lock(hashtextextended(pid::text,0));
        INSERT INTO context_change(project_id,entity,operation,record) VALUES(pid,TG_TABLE_NAME,TG_OP,rowdata);
      END LOOP;
      RETURN NULL;
    END $$""")
    op.execute("CREATE TRIGGER pb_repository_activity AFTER INSERT OR UPDATE OR DELETE ON repository_activity FOR EACH ROW EXECUTE FUNCTION pb_repository_context()")

def downgrade():
    op.execute("DROP TRIGGER pb_repository_activity ON repository_activity")
    op.execute("DROP FUNCTION pb_repository_context()")
