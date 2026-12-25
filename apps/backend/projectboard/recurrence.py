"""PB-1604: a new occurrence is created once, inside the task completion transaction."""
from calendar import monthrange
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import ForeignKey, String, select
from sqlalchemy.orm import Mapped, mapped_column

from . import clock
from .auth import identity
from .core import READ, WRITE, get_project
from .core_models import Task
from .database import Base, session_factory
from .lease_guard import enforce_lease
from .planning_models import TaskPlan
from .workspaces import access, require_human

router = APIRouter(prefix="/api/v1")
Frequency = Literal["daily", "weekly", "monthly"]


class RepeatRule(Base):
    __tablename__ = "task_repeat"
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True)
    frequency: Mapped[str] = mapped_column(String(12))
    successor: Mapped[UUID | None] = mapped_column(ForeignKey("task.id"))
    anchor_day: Mapped[int | None]


class Rule(BaseModel):
    frequency: Frequency | None


class State(Rule):
    successor: UUID | None


def state(rule):
    return State(frequency=rule.frequency if rule else None, successor=rule.successor if rule else None)


def find_task(db, pid, tid):
    task = db.get(Task, tid)
    if not task or task.project_id != pid:
        raise HTTPException(404, "Task not found")
    return task


@router.get("/projects/{pid}/tasks/{tid}/repeat", response_model=State)
def read_repeat(pid: UUID, tid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        get_project(db, pid, subject, READ)
        find_task(db, pid, tid)
        return state(db.get(RepeatRule, tid))


@router.put("/projects/{pid}/tasks/{tid}/repeat", response_model=State)
def set_repeat(pid: UUID, tid: UUID, body: Rule, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, WRITE, True)
        require_human(db, project.workspace_id, subject)
        task = find_task(db, pid, tid)
        enforce_lease(db, project, tid, subject, None)
        if project.status == "archived":
            raise HTTPException(409, "Project archived")
        rule = db.get(RepeatRule, tid)
        if task.status in ("done", "cancelled") or (rule and rule.successor):
            raise HTTPException(409, "Task closed")
        if not body.frequency:
            if rule:
                db.delete(rule)
            return state(None)
        if not rule:
            rule = RepeatRule(task_id=tid)
            db.add(rule)
        rule.frequency = body.frequency
        rule.anchor_day = None
        return state(rule)


def next_due(start: date, frequency: str, anchor: int) -> date:
    if frequency == "monthly":
        first = start.replace(day=28) + timedelta(days=4)
        return first.replace(day=min(anchor, monthrange(first.year, first.month)[1]))
    return start + timedelta(days=7 if frequency == "weekly" else 1)


def next_after(due: date, frequency: str, anchor: int, today: date) -> date:
    """The next date in the rhythm of `due` that lies after today. Counting from the planned date and not from the day
    of completion keeps "every Monday" on Mondays when a task is finished late."""
    if frequency == "monthly":
        result = next_due(due, frequency, anchor)
        while result <= today:
            result = next_due(result, frequency, anchor)
        return result
    step = 7 if frequency == "weekly" else 1
    periods = max(1, (today - due).days // step + 1)
    return due + timedelta(days=periods * step)


def on_completion(db, project, task):
    """Caller holds the project lock. Reopening and completing the same task never clones it twice."""
    rule = db.get(RepeatRule, task.id)
    if not rule or rule.successor:
        return
    plan = db.get(TaskPlan, task.id)
    assignee = plan.assignee if plan else None
    if assignee and access(db, project.workspace_id, assignee)[0] is None:
        assignee = None
    today = clock.today()
    start = plan.due_date if plan and plan.due_date else today
    anchor = rule.anchor_day or start.day
    try:
        due = next_after(start, rule.frequency, anchor, today)
    except OverflowError:
        raise HTTPException(409, "Repeat date out of range") from None
    successor = Task(project_id=project.id, number=project.next_task_number, title=task.title,
                     description=task.description, priority=task.priority, status="backlog")
    project.next_task_number += 1
    db.add(successor)
    db.flush()
    rule.successor = successor.id
    db.add(TaskPlan(task_id=successor.id, assignee=assignee, due_date=due))
    db.add(RepeatRule(task_id=successor.id, frequency=rule.frequency, anchor_day=anchor))
    # Carry the obligations, never the evidence, approvals or completed checkmarks.
    from .verification_models import Criterion
    from .task_details import ChecklistItem
    for criterion in db.scalars(select(Criterion).where(Criterion.task_id == task.id, Criterion.active.is_(True)).order_by(*Criterion.in_order())):
        db.add(Criterion(task_id=successor.id, description=criterion.description, required=criterion.required))
    for item in db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == task.id).order_by(*ChecklistItem.in_order())):
        db.add(ChecklistItem(task_id=successor.id, title=item.title, done=False))
