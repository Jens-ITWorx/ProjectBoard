from alembic import op
import sqlalchemy as sa
revision="0011"
down_revision="0010"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("verification_criterion",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("task_id",sa.Uuid(),sa.ForeignKey("task.id"),nullable=False),sa.Column("description",sa.Text(),nullable=False),sa.Column("required",sa.Boolean(),nullable=False))
    op.create_index("ix_verification_criterion_task_id","verification_criterion",["task_id"])
    op.create_table("verification_evidence",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("criterion_id",sa.Uuid(),sa.ForeignKey("verification_criterion.id"),nullable=False),sa.Column("kind",sa.String(32),nullable=False),sa.Column("reference",sa.Text(),nullable=False),sa.Column("submitted_by",sa.String(255),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_verification_evidence_criterion_id","verification_evidence",["criterion_id"])
    op.create_table("verification_review",sa.Column("id",sa.Uuid(),primary_key=True),sa.Column("evidence_id",sa.Uuid(),sa.ForeignKey("verification_evidence.id"),nullable=False),sa.Column("decision",sa.String(16),nullable=False),sa.Column("reviewer",sa.String(255),nullable=False),sa.Column("note",sa.Text(),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_verification_review_evidence_id","verification_review",["evidence_id"])

def downgrade():
    op.drop_table("verification_review")
    op.drop_table("verification_evidence")
    op.drop_table("verification_criterion")
