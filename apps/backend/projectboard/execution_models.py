"""Durable per-task execution requests, distinct from review and original Hermes leases."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class HermesExecution(Base):
    __tablename__ = "hermes_execution"
    __table_args__ = (
        Index("ix_hermes_execution_task_created", "task_id", "created_at"),
        Index("ix_hermes_execution_project_state", "project_id", "state"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"))
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"))
    repository_id: Mapped[UUID] = mapped_column(ForeignKey("repository.id"))
    requester_id: Mapped[UUID] = mapped_column(ForeignKey("agent.id"))
    spec: Mapped[dict] = mapped_column(JSON)
    claim_snapshot: Mapped[str] = mapped_column(String(64))
    scope_digest: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16))
    lane: Mapped[str] = mapped_column(String(16))
    policy_revision: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lost_leases: Mapped[int] = mapped_column(Integer, default=0)
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executor_id: Mapped[UUID | None] = mapped_column(ForeignKey("agent.id"))
    lease_token: Mapped[UUID | None] = mapped_column(nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    receipt: Mapped[dict | None] = mapped_column(JSON)
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("agent.id"))
    review_decision: Mapped[str | None] = mapped_column(String(32))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_snapshot: Mapped[str | None] = mapped_column(String(64))
    failure_category: Mapped[str | None] = mapped_column(String(32))
    failure_detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TaskWorkType(Base):
    """Author-owned intent; a model may request classification, never approve its own type."""
    __tablename__ = "task_work_type"
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True)
    mode: Mapped[str | None] = mapped_column(String(24))
    requested_mode: Mapped[str | None] = mapped_column(String(24))
    updated_by: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WorkerLane(Base):
    """PB-2102: whether a worker lane stands still in a workspace. ProjectBoard only enforces this; the Engineering
    Dashboard (or an owner) decides it. Without a row nothing is paused."""
    __tablename__ = "worker_lane"
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspace.id", ondelete="CASCADE"), primary_key=True)
    lane: Mapped[str] = mapped_column(String(16), primary_key=True)
    paused: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(Text, default="")
    # The dashboard's own policy revision; an older decision never replaces a newer one.
    revision: Mapped[int | None] = mapped_column(Integer)
    updated_by: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
