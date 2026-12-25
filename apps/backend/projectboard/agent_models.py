from uuid import UUID,uuid4
from datetime import datetime
from sqlalchemy import ForeignKey,String,DateTime,Text,UniqueConstraint,JSON,false
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base

class Agent(Base):
    __tablename__="agent"
    __table_args__=(UniqueConstraint("workspace_id","subject"),)
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    workspace_id:Mapped[UUID]=mapped_column(ForeignKey("workspace.id"))
    subject:Mapped[str]=mapped_column(String(255))
    permission:Mapped[str]=mapped_column(String(16))
    name:Mapped[str|None]=mapped_column(String(100),nullable=True)
    project_ids: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    managed_membership: Mapped[bool] = mapped_column(default=False, server_default=false())
    # PB-2002: which unassigned tasks a Hermes worker may take: every one, or only those labelled hermes-auto.
    task_mode: Mapped[str] = mapped_column(String(16), default="all", server_default="all")

class Lease(Base):
    claim_snapshot: Mapped[str | None] = mapped_column(String(64))
    __tablename__="task_lease"
    task_id:Mapped[UUID]=mapped_column(ForeignKey("task.id"),primary_key=True)
    agent_id:Mapped[UUID]=mapped_column(ForeignKey("agent.id"))
    token:Mapped[UUID]=mapped_column(default=uuid4)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))

class AgentEvent(Base):
    __tablename__="agent_event"
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    project_id:Mapped[UUID]=mapped_column(ForeignKey("project.id"),index=True)
    agent_id:Mapped[UUID]=mapped_column(ForeignKey("agent.id"))
    task_id:Mapped[UUID|None]=mapped_column(ForeignKey("task.id"))
    action:Mapped[str]=mapped_column(String(32))
    note:Mapped[str]=mapped_column(Text,default="")
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
