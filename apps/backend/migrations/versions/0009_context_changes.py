from alembic import op
import sqlalchemy as sa
revision="0009"
down_revision="0008"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("context_change",sa.Column("seq",sa.BigInteger(),primary_key=True,autoincrement=True),sa.Column("project_id",sa.Uuid(),nullable=False),sa.Column("entity",sa.Text(),nullable=False),sa.Column("operation",sa.Text(),nullable=False),sa.Column("record",sa.JSON(),nullable=False))
    op.create_index("ix_context_change_project_seq","context_change",["project_id","seq"])
    op.execute("""CREATE FUNCTION pb_context_change() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE rowdata jsonb; pid uuid;
    BEGIN
      rowdata := CASE WHEN TG_OP='DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
      IF TG_TABLE_NAME='project' THEN pid := (rowdata->>'id')::uuid;
      ELSIF TG_TABLE_NAME IN ('task','agent_event','project_repository') THEN pid := (rowdata->>'project_id')::uuid;
      ELSIF TG_TABLE_NAME IN ('checklist_item','task_dependency') THEN SELECT project_id INTO pid FROM task WHERE id=(rowdata->>'task_id')::uuid;
      END IF;
      IF pid IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(pid::text,0));
        INSERT INTO context_change(project_id,entity,operation,record) VALUES(pid,TG_TABLE_NAME,TG_OP,rowdata);
      END IF;
      RETURN NULL;
    END $$""")
    for table in ("project","task","agent_event","project_repository","checklist_item","task_dependency"):
        op.execute(f"CREATE TRIGGER pb_context_{table} AFTER INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION pb_context_change()")

def downgrade():
    for table in ("project","task","agent_event","project_repository","checklist_item","task_dependency"):
        op.execute(f"DROP TRIGGER pb_context_{table} ON {table}")
    op.execute("DROP FUNCTION pb_context_change()")
    op.drop_table("context_change")
