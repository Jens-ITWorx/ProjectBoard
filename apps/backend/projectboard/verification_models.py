from uuid import UUID,uuid4
from datetime import datetime
from sqlalchemy import BigInteger,Boolean,ForeignKey,String,Text,DateTime,JSON,false,select
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base
from .task_details import next_position

def criterion_position(context):
    """PB-2102: a new version of a criterion keeps the place of the one it replaces; anything else goes to the end."""
    previous=context.get_current_parameters().get("supersedes_id")
    place=None if previous is None else context.connection.scalar(select(Criterion.position).where(Criterion.id==previous))
    return next_position() if place is None else place

class Criterion(Base):
    __tablename__="verification_criterion"
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    task_id:Mapped[UUID]=mapped_column(ForeignKey("task.id"),index=True)
    description:Mapped[str]=mapped_column(Text)
    required:Mapped[bool]=mapped_column(default=True)
    active:Mapped[bool]=mapped_column(default=True,server_default='true')
    supersedes_id:Mapped[UUID|None]=mapped_column(ForeignKey('verification_criterion.id'))
    position:Mapped[int]=mapped_column(BigInteger,default=criterion_position)

    @classmethod
    def in_order(cls):
        return cls.position,cls.id

class Evidence(Base):
    __tablename__="verification_evidence"
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    criterion_id:Mapped[UUID]=mapped_column(ForeignKey("verification_criterion.id"),index=True)
    kind:Mapped[str]=mapped_column(String(32))
    reference:Mapped[str]=mapped_column(Text)
    attestation:Mapped[dict|None]=mapped_column(JSON,nullable=True)
    submitted_by:Mapped[str]=mapped_column(String(255))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))

class Review(Base):
    __tablename__="verification_review"
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    evidence_id:Mapped[UUID]=mapped_column(ForeignKey("verification_evidence.id"),index=True)
    decision:Mapped[str]=mapped_column(String(16))
    reviewer:Mapped[str]=mapped_column(String(255))
    note:Mapped[str]=mapped_column(Text)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    # PB-1403: the submitter reviewed their own evidence because nobody else in the workspace could.
    self_review:Mapped[bool]=mapped_column(Boolean,default=False,server_default=false())
