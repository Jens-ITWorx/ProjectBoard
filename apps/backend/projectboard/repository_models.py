from datetime import datetime
from uuid import UUID,uuid4
from sqlalchemy import DateTime,ForeignKey,Integer,JSON,String,Boolean,UniqueConstraint
from sqlalchemy.orm import Mapped,mapped_column
from .database import Base
from .models import Workspace

class Repository(Base):
    __tablename__="repository"
    __table_args__=(UniqueConstraint("workspace_id","provider","instance","external_id"),)
    id:Mapped[UUID]=mapped_column(primary_key=True,default=uuid4)
    workspace_id:Mapped[UUID]=mapped_column(ForeignKey(Workspace.__table__.c.id),index=True)
    provider:Mapped[str]=mapped_column(String(32))
    instance:Mapped[str]=mapped_column(String(500))
    external_id:Mapped[str]=mapped_column(String(100))
    full_name:Mapped[str]=mapped_column(String(500))
    default_branch:Mapped[str]=mapped_column(String(255))
    private:Mapped[bool]=mapped_column(Boolean)
    sync_checkpoint:Mapped[dict | None]=mapped_column(JSON)
    sync_after:Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    sync_lease_until:Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    synced_at:Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    # PB-2104: why the last pass failed, and how many passes in a row fetched nothing (drives the backoff).
    last_error:Mapped[str | None]=mapped_column(String(200))
    last_error_status:Mapped[int | None]=mapped_column(Integer)
    sync_failures:Mapped[int]=mapped_column(Integer,default=0,server_default="0")

class ProjectRepository(Base):
    __tablename__="project_repository"
    project_id:Mapped[UUID]=mapped_column(ForeignKey("project.id",ondelete="CASCADE"),primary_key=True)
    repository_id:Mapped[UUID]=mapped_column(ForeignKey("repository.id",ondelete="CASCADE"),primary_key=True)
