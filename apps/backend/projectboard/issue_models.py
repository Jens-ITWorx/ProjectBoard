"""Links between ProjectBoard tasks and Gitea issues, and task comments mirrored to issues."""
from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base
from . import core_models, repository_models  # noqa: F401  (register referenced tables)


class IssueSync(Base):
    """Issue sync configuration and worker progress, kept out of the audited project_repository journal."""
    __tablename__ = "issue_sync"
    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), primary_key=True)
    repository_id: Mapped[UUID] = mapped_column(ForeignKey("repository.id", ondelete="CASCADE"), unique=True)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resume: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    cursor: Mapped[int | None] = mapped_column(BigInteger)
    since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))


class TaskIssueLink(Base):
    __tablename__ = "task_issue_link"
    __table_args__ = (UniqueConstraint("repository_id", "issue_number", name="uq_task_issue_link_issue"),)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True)
    repository_id: Mapped[UUID] = mapped_column(ForeignKey("repository.id", ondelete="CASCADE"), index=True)
    issue_number: Mapped[int | None] = mapped_column(Integer)
    # creating: reserved before the provider call; linked: in sync; error: retried when due.
    state: Mapped[str] = mapped_column(String(16), default="creating")
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict | None] = mapped_column(JSON)
    last_error: Mapped[str | None] = mapped_column(String(300))
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TaskComment(Base):
    __tablename__ = "task_comment"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    # Subject of the member or agent who wrote it (migration 0031); None for comments written in Gitea.
    author: Mapped[str | None] = mapped_column(String(255))
    author_kind: Mapped[str] = mapped_column(String(16))  # member, agent or gitea
    author_name: Mapped[str | None] = mapped_column(String(100))  # Gitea login for comments made in Gitea
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # None: not mirrored; pending/posting/posted: Gitea issue comment outbox state.
    issue_state: Mapped[str | None] = mapped_column(String(16), index=True)
    issue_comment_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
