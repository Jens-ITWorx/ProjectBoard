"""Project task table (PB-1101): server-side filters, sorting, paging and bulk changes."""
import re
from datetime import date
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, func, or_, select
from .auth import identity
from .core import BOARD_GAP, READ, WRITE, Priority, TaskOut, TaskStatus, column_end, get_project, status_gates, task_data
from .core_models import Task
from .database import session_factory
from .lease_guard import enforce_lease
from .models import Membership
from .planning_models import TaskPlan
from .task_details import ChecklistItem, TaskDependency
from .workspaces import require_human, require_membership

router = APIRouter(prefix="/api/v1")

STATUS_ORDER = ["inbox", "backlog", "ready", "in_progress", "verification", "done", "cancelled"]
PRIORITY_ORDER = ["critical", "high", "normal", "low"]
SortKey = Literal["key", "title", "status", "priority", "assignee", "due_date", "progress"]


class TaskRow(TaskOut):
    blocked: bool = False
    assignee: str | None = None
    due_date: date | None = None
    checklist_done: int = 0
    checklist_total: int = 0


class TaskTable(BaseModel):
    tasks: list[TaskRow]
    total: int = Field(description="Tasks matching the filters")
    done: int = Field(description="Done tasks in the project, regardless of filters")
    active: int = Field(description="Non-cancelled tasks in the project, regardless of filters")
    closed: int = Field(description="Done and cancelled tasks in the project, regardless of filters")


class BulkValues(BaseModel):
    due_date: date | None = None
    status: TaskStatus | None = None
    priority: Priority | None = None
    assignee: str | None = None


class BulkChange(BaseModel):
    due_date: date | None = None
    set_due_date: bool = False
    task_ids: list[UUID] = Field(min_length=1, max_length=200)
    status: TaskStatus | None = None
    priority: Priority | None = None
    assignee: str | None = Field(default=None, max_length=255, description="Set to null together with set_assignee to clear")
    set_assignee: bool = False
    expected: dict[UUID, BulkValues] | None = None


class BulkResult(BaseModel):
    updated: int


def completion_order(db, ids):
    """The tasks of one bulk change, with prerequisites and subtasks before the tasks that wait for them. Finishing a
    parent together with its subtasks is allowed, so the gates must see the subtasks finished first."""
    chosen = set(ids)
    waits = {tid: set() for tid in ids}
    for child, parent in db.execute(select(Task.id, Task.parent_id).where(Task.id.in_(chosen), Task.parent_id.in_(chosen))):
        waits[parent].add(child)
    for tid, prerequisite in db.execute(select(TaskDependency.task_id, TaskDependency.prerequisite_id).where(
            TaskDependency.task_id.in_(chosen), TaskDependency.prerequisite_id.in_(chosen))):
        waits[tid].add(prerequisite)
    ordered, placed = [], set()
    while len(ordered) < len(ids):
        ready = [tid for tid in ids if tid not in placed and waits[tid] <= placed]
        if not ready:  # tasks that wait for each other: let the gates name the first one
            ready = [tid for tid in ids if tid not in placed]
        ordered += ready
        placed.update(ready)
    return ordered


def _rank(column, order):
    return case({value: index for index, value in enumerate(order)}, value=column, else_=len(order))


@router.get("/projects/{pid}/task-table", response_model=TaskTable)
def task_table(
    pid: UUID,
    subject: str = Depends(identity),
    q: str = "",
    status: TaskStatus | None = None,
    priority: Priority | None = None,
    assignee: str | None = None,
    unassigned: bool = False,
    open: bool = False,
    sort: SortKey = "key",
    direction: Literal["asc", "desc"] = "asc",
    limit: int = 50,
    offset: int = 0,
):
    with session_factory()() as db:
        p = get_project(db, pid, subject, READ)
        done_count = func.count(ChecklistItem.id).filter(ChecklistItem.done.is_(True))
        checklist = (
            select(ChecklistItem.task_id.label("task_id"), done_count.label("done"), func.count(ChecklistItem.id).label("total"))
            .group_by(ChecklistItem.task_id)
            .subquery()
        )
        from .dashboard import blocked_condition
        query = (
            select(Task, TaskPlan.assignee, TaskPlan.due_date, checklist.c.done, checklist.c.total,
                   and_(Task.status.not_in(["done", "cancelled"]), blocked_condition()).label("blocked"))
            .outerjoin(TaskPlan, TaskPlan.task_id == Task.id)
            .outerjoin(checklist, checklist.c.task_id == Task.id)
            .where(Task.project_id == pid)
        )
        text = q.strip()
        if text:
            number = re.fullmatch(rf"(?:{re.escape(p.key)}-?)?0*(\d+)", text, re.IGNORECASE)
            escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            match = Task.title.ilike(f"%{escaped}%", escape="\\")
            query = query.where(or_(match, Task.number == int(number.group(1))) if number else match)
        if status:
            query = query.where(Task.status == status)
        elif open:
            # PB-1413: the list shows open work unless asked for done and cancelled too.
            query = query.where(Task.status.not_in(["done", "cancelled"]))
        if priority:
            query = query.where(Task.priority == priority)
        if unassigned:
            query = query.where(TaskPlan.assignee.is_(None))
        elif assignee:
            query = query.where(TaskPlan.assignee == assignee)
        progress = func.coalesce(checklist.c.done * 1.0 / func.nullif(checklist.c.total, 0), -1)
        column = {
            "key": Task.number,
            "title": func.lower(Task.title),
            "status": _rank(Task.status, STATUS_ORDER),
            "priority": _rank(Task.priority, PRIORITY_ORDER),
            # PB-1401: sort by the name people see, not by the OIDC subject.
            "assignee": func.lower(func.coalesce(Membership.display_name, TaskPlan.assignee)),
            "due_date": TaskPlan.due_date,
            "progress": progress,
        }[sort]
        if sort == "assignee":
            query = query.outerjoin(Membership, and_(Membership.workspace_id == p.workspace_id, Membership.subject == TaskPlan.assignee))
        ordered = column.desc() if direction == "desc" else column.asc()
        total = db.scalar(select(func.count()).select_from(query.subquery()))
        from .core import historical_done
        rows = db.execute(query.add_columns(historical_done()).order_by(ordered.nulls_last(), Task.number).limit(max(1, min(limit, 200))).offset(max(0, offset)))
        counts = dict(db.execute(select(Task.status, func.count(Task.id)).where(Task.project_id == pid).group_by(Task.status)).all())
        return {
            "tasks": [
                {**task_data(t, p), "assignee": who, "due_date": due, "checklist_done": d or 0, "checklist_total": n or 0,
                 "blocked": blocked, "historical_done": historic}
                for t, who, due, d, n, blocked, historic in rows
            ],
            "total": total,
            "done": counts.get("done", 0),
            "active": sum(v for k, v in counts.items() if k != "cancelled"),
            "closed": counts.get("done", 0) + counts.get("cancelled", 0),
        }


@router.post("/projects/{pid}/tasks/bulk", response_model=BulkResult)
def bulk_change(pid: UUID, body: BulkChange, subject: str = Depends(identity)):
    """Change status, priority and/or assignee of many tasks at once. All-or-nothing: the first task
    that may not change aborts the whole change with a 409 naming that task."""
    if body.status is None and body.priority is None and not body.set_assignee and not body.set_due_date:
        raise HTTPException(422, "Nothing to change")
    with session_factory()() as db, db.begin():
        p = get_project(db, pid, subject, WRITE, True)
        require_human(db, p.workspace_id, subject)
        if p.status == "archived":
            raise HTTPException(409, "Project archived")
        if body.set_assignee and body.assignee:
            require_membership(db, p.workspace_id, body.assignee, READ, project_id=p.id)
        ids = list(dict.fromkeys(body.task_ids))
        tasks = {t.id: t for t in db.scalars(select(Task).where(Task.project_id == pid, Task.id.in_(ids)).with_for_update())}
        if len(tasks) != len(ids):
            raise HTTPException(404, "Task not found")
        plans = {r.task_id: r for r in db.scalars(select(TaskPlan).where(TaskPlan.task_id.in_(ids)))} if body.set_assignee or body.set_due_date else {}
        for tid in ids:
            t = tasks[tid]
            try:
                enforce_lease(db, p, tid, subject, None)
                if body.expected is not None:
                    old = body.expected.get(tid)
                    if (old is None or body.status and old.status != t.status
                            or body.priority and old.priority != t.priority
                            or body.set_due_date and old.due_date != getattr(plans.get(tid), "due_date", None)
                            or body.set_assignee and old.assignee != getattr(plans.get(tid), "assignee", None)):
                        raise HTTPException(409, "Task changed")
            except HTTPException as error:
                raise HTTPException(error.status_code, {"detail": error.detail, "task": task_data(t, p)["key"]}) from None
        end = column_end(db, pid, body.status) if body.status else None
        moving = [tid for tid in ids if body.status and body.status != tasks[tid].status]
        positions = {tid: None if end is None else end + index * BOARD_GAP for index, tid in enumerate(moving)}
        for tid in completion_order(db, ids) if body.status == "done" else ids:
            t = tasks[tid]
            completing = body.status == "done" and t.status != "done"
            if tid in positions:
                try:
                    status_gates(db, t, body.status)
                except HTTPException as error:
                    raise HTTPException(error.status_code, {"detail": error.detail, "task": task_data(t, p)["key"]}) from None
                t.status = body.status
                t.board_position = positions[tid]
            if body.priority:
                t.priority = body.priority
            if body.set_assignee or body.set_due_date:
                plan = plans.get(tid)
                if plan is None:
                    plan = TaskPlan(task_id=tid)
                    db.add(plan)
                if body.set_assignee:
                    plan.assignee = body.assignee or None
                if body.set_due_date:
                    plan.due_date = body.due_date
            if completing:
                from .recurrence import on_completion
                on_completion(db, p, t)
        return {"updated": len(ids)}
