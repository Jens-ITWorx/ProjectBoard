from uuid import UUID, uuid4
from sqlalchemy import ForeignKey, Index, false, String, Text, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base

class Project(Base):
    __tablename__ = "project"
    __table_args__ = (UniqueConstraint("workspace_id", "key"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspace.id"), index=True)
    key: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="active")
    next_task_number: Mapped[int] = mapped_column(Integer, default=1)

class Task(Base):
    hermes_auto: Mapped[bool] = mapped_column(default=False, server_default=false())
    board_position:Mapped[int|None]=mapped_column(__import__('sqlalchemy').BigInteger,nullable=True)
    __tablename__ = "task"
    # Indexes match migrations 0002, 0021 and 0027; the trigram indexes exist only on PostgreSQL (migration 0027).
    __table_args__ = (
        UniqueConstraint("project_id", "number"),
        UniqueConstraint("project_id", "import_key", name="uq_task_project_import_key"),
        Index("ix_task_project_status_position", "project_id", "status", "board_position"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    import_key: Mapped[str | None] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="backlog")
    priority: Mapped[str] = mapped_column(String(16), default="normal")

    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("task.id"), index=True)
    blocker: Mapped[str | None] = mapped_column(String(2000))
