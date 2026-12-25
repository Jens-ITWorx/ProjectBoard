import os
from uuid import UUID,uuid4
from datetime import datetime,timedelta
from sqlalchemy import ForeignKey,Index,String,Text,JSON,DateTime,UniqueConstraint
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base

def stale_after():
    """PB-2104: how long an enabled integration may go without a run before it counts as overdue."""
    try:
        seconds=int(os.getenv("PROJECTBOARD_INTEGRATION_STALE_AFTER") or 3600)
    except ValueError:
        seconds=3600
    return timedelta(seconds=max(900,seconds))

class Integration(Base):
    __tablename__="ecosystem_integration"
    __table_args__=(UniqueConstraint("project_id","source"),)
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    project_id:Mapped[UUID]=mapped_column(ForeignKey("project.id"))
    source:Mapped[str]=mapped_column(String(32))
    enabled:Mapped[bool]=mapped_column(default=True)

class IntegrationEvent(Base):
    __tablename__="ecosystem_event"
    __table_args__=(UniqueConstraint("integration_id","external_id"),)
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    integration_id:Mapped[UUID]=mapped_column(ForeignKey("ecosystem_integration.id"))
    external_id:Mapped[str]=mapped_column(String(200))
    kind:Mapped[str]=mapped_column(String(64))
    payload:Mapped[dict]=mapped_column(JSON)
    state:Mapped[str]=mapped_column(String(20),default="pending")
    attempts:Mapped[int]=mapped_column(default=0)
    received_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    next_attempt:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    error:Mapped[str|None]=mapped_column(Text)

class SyncRun(Base):
    __tablename__="ecosystem_sync_run"
    __table_args__=(Index("ix_sync_run_integration_started","integration_id","started_at"),)
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    integration_id:Mapped[UUID]=mapped_column(ForeignKey("ecosystem_integration.id"))
    started_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    finished_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    state:Mapped[str]=mapped_column(String(20))
    accepted:Mapped[int]=mapped_column(default=0)
