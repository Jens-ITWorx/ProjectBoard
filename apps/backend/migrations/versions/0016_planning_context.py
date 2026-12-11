from alembic import op
revision="0016"
down_revision="0015"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""CREATE FUNCTION pb_planning_context() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE rowdata jsonb; pid uuid;
    BEGIN
      rowdata := CASE WHEN TG_OP='DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
      IF TG_TABLE_NAME='milestone' THEN pid := (rowdata->>'project_id')::uuid;
      ELSE SELECT project_id INTO pid FROM task WHERE id=(rowdata->>'task_id')::uuid;
      END IF;
      IF pid IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(pid::text,0));
        INSERT INTO context_change(project_id,entity,operation,record) VALUES(pid,TG_TABLE_NAME,TG_OP,rowdata);
      END IF;
      RETURN NULL;
    END $$""")
    for table in ("milestone","task_plan"):
        op.execute(f"CREATE TRIGGER pb_context_{table} AFTER INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION pb_planning_context()")

def downgrade():
    for table in ("milestone","task_plan"):
        op.execute(f"DROP TRIGGER pb_context_{table} ON {table}")
    op.execute("DROP FUNCTION pb_planning_context()")
