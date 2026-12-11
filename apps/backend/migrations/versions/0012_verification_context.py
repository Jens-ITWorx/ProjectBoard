from alembic import op
revision="0012"
down_revision="0011"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE FUNCTION pb_verification_context() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE rowdata jsonb; pid uuid;
    BEGIN
      rowdata := CASE WHEN TG_OP='DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
      IF TG_TABLE_NAME='verification_criterion' THEN
        SELECT project_id INTO pid FROM task WHERE id=(rowdata->>'task_id')::uuid;
      ELSIF TG_TABLE_NAME='verification_evidence' THEN
        SELECT t.project_id INTO pid FROM task t JOIN verification_criterion c ON c.task_id=t.id WHERE c.id=(rowdata->>'criterion_id')::uuid;
      ELSE
        SELECT t.project_id INTO pid FROM task t JOIN verification_criterion c ON c.task_id=t.id JOIN verification_evidence e ON e.criterion_id=c.id WHERE e.id=(rowdata->>'evidence_id')::uuid;
      END IF;
      IF pid IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(pid::text,0));
        INSERT INTO context_change(project_id,entity,operation,record) VALUES(pid,TG_TABLE_NAME,TG_OP,rowdata);
      END IF;
      RETURN NULL;
    END $$""")
    for table in ("verification_criterion","verification_evidence","verification_review"):
        op.execute(f"CREATE TRIGGER pb_context_{table} AFTER INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION pb_verification_context()")

def downgrade():
    for table in ("verification_criterion","verification_evidence","verification_review"):
        op.execute(f"DROP TRIGGER pb_context_{table} ON {table}")
    op.execute("DROP FUNCTION pb_verification_context()")
