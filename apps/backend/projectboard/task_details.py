import time
from threading import Lock
from uuid import UUID, uuid4
from sqlalchemy import BigInteger, ForeignKey, String, Boolean, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from .database import Base

_last_position = 0
_position_lock = Lock()


def next_position() -> int:
    """PB-2102: the end of any list. The clock in microseconds, never the same value twice in this process, so every
    module that adds rows keeps their order without having to count what is already there. The migration gives the
    column the same default in PostgreSQL, for the native issue worker."""
    global _last_position
    with _position_lock:
        _last_position = max(_last_position + 1, time.time_ns() // 1000)
        return _last_position


class ChecklistItem(Base):
    __tablename__ = "checklist_item"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    # Shown in this order; ids are random.
    position: Mapped[int] = mapped_column(BigInteger, default=next_position)

    @classmethod
    def in_order(cls):
        return cls.position, cls.id

class TaskDependency(Base):
    __tablename__ = "task_dependency"
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True)
    prerequisite_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True, index=True)
