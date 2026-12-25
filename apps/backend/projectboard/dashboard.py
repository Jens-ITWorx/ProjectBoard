"""PB-1104: one call for the workspace overview. Only real data; every count has a matching filtered view."""
from datetime import date, datetime
from typing import Any
from uuid import UUID
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import aliased
from . import clock, responses as out
from .auth import identity
from .context_changes import ContextChange
from .core import READ, TaskStatus, Priority
from .core_models import Project, Task
from .database import session_factory
from .planning_models import TaskPlan
from .task_details import TaskDependency
from .workspaces import require_membership

router = APIRouter(prefix="/api/v1")
OPEN = ("done", "cancelled")
LIMIT = 8


class Chain(BaseModel):
    criteria: int
    evidenced: int
    approved: int


class DashTask(BaseModel):
    id: UUID
    project_id: UUID
    project: str
    key: str
    title: str
    status: TaskStatus
    priority: Priority
    assignee: str | None
    due_date: date | None
    reason: str | None = None
    waiting_on: list[str] = []
    # PB-1411: the other panels this task also appears in (focus, blocked, overdue, review), so overlap is visible.
    also: list[str] = []
    # PB-1503: for tasks waiting for review, the verification chain: active criteria, how many have evidence,
    # how many are approved (from the verification engine, the same result the task's Verificatie tab shows).
    chain: Chain | None = None


class Counts(BaseModel):
    open: int
    focus: int
    blocked: int
    overdue: int
    review: int
    done: int


class Pulse(BaseModel):
    counts: Counts


class DashActivity(BaseModel):
    """PB-1407: the same readable entry as the project activity list (who, which task, what changed), plus the project."""
    seq: int
    seqs: list[int]
    project_id: UUID
    project: str
    entity: str
    operation: str
    recorded_at: datetime | None
    actor: dict | None
    task: dict | None
    label: str | None
    detail: dict
    changes: list[dict]


class DashProject(BaseModel):
    id: UUID
    name: str
    status: str
    total: int
    done: int
    blocked: int
    overdue: int


class Dashboard(BaseModel):
    historical_done: int = 0
    unassigned_open: int = 0
    today: date
    counts: Counts
    # PB-1503: tasks per status in live projects; the overview's flow band. Sums to every task in those projects.
    flow: dict[TaskStatus, int]
    focus: list[DashTask]
    blocked: list[DashTask]
    overdue: list[DashTask]
    review: list[DashTask]
    activity: list[DashActivity]
    portfolio: list[DashProject]
    resume: list[DashTask]


def focus_condition(today):
    """PB-1411: Focus is bounded: work in progress, due today or earlier, critical, or ready with high priority. Plain
    'high' work without a date waits in Mijn werk, so Focus stays a short list."""
    return or_(
        Task.status == "in_progress",
        TaskPlan.due_date <= today,
        Task.priority == "critical",
        and_(Task.status == "ready", Task.priority == "high"),
    )


def blocked_condition():
    """A task is blocked by an explicit blocker or by a prerequisite that is not done yet."""
    prereq = aliased(Task)
    # PB-0902: an uncorrelated IN, which PostgreSQL evaluates once into a hash table. The correlated EXISTS it
    # replaces was run per task and, on the small dependency table, as a sequential scan each time.
    waiting = (
        select(TaskDependency.task_id)
        .join(prereq, prereq.id == TaskDependency.prerequisite_id)
        .where(prereq.status != "done")
    )
    return or_(Task.blocker.is_not(None), Task.id.in_(waiting))


def conditions(subject, today):
    open_ = Task.status.not_in(OPEN)
    return {
        "open": open_,
        "focus": and_(open_, TaskPlan.assignee == subject, focus_condition(today)),
        "blocked": and_(open_, blocked_condition()),
        "overdue": and_(open_, TaskPlan.due_date < today),
        "review": Task.status == "verification",
        "done": Task.status == "done",
    }


def aggregates(wid, filters, *, by_project=True, archived=False):
    """Keep the live strip, dashboard and portfolio on one definition of each figure."""
    statement = (
        select(*(func.count(Task.id).filter(cond).label(name) for name, cond in filters.items()))
        .select_from(Project).outerjoin(Task, Task.project_id == Project.id).outerjoin(TaskPlan, TaskPlan.task_id == Task.id)
        .where(Project.workspace_id == wid)
    )
    if not archived:
        statement = statement.where(Project.status != "archived")
    if by_project:
        statement = (statement.add_columns(Project.id, Project.name, Project.status,
                                           func.count(Task.id).filter(Task.status != "cancelled").label("total"))
                     .group_by(Project.id, Project.name, Project.status).order_by(Project.name, Project.id))
    return statement


@router.get("/workspaces/{wid}/pulse", response_model=Pulse)
def pulse(wid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        require_membership(db, wid, subject, READ)
        query = aggregates(wid, conditions(subject, clock.today()), by_project=False)
        return {"counts": dict(db.execute(query).mappings().one())}


@router.get("/workspaces/{wid}/dashboard", response_model=Dashboard)
def dashboard(wid: UUID, subject: str = Depends(identity)):
    today = clock.today()
    with session_factory()() as db:
        require_membership(db, wid, subject, READ)
        base = (
            select(Task.id, Task.number, Task.title, Task.status, Task.priority, Task.blocker,
                   Project.id.label("project_id"), Project.key.label("project_key"), Project.name.label("project"),
                   TaskPlan.due_date, TaskPlan.assignee)
            .join(Project, Project.id == Task.project_id)
            .outerjoin(TaskPlan, TaskPlan.task_id == Task.id)
            .where(Project.workspace_id == wid, Project.status != "archived")
        )
        filters = conditions(subject, today)
        focus, blocked, overdue, review = (filters[k] for k in ("focus", "blocked", "overdue", "review"))

        def rows(condition, *order, limit=LIMIT):
            return db.execute(base.where(condition).order_by(*order, Task.number, Task.id).limit(limit)).all()

        def data(row, **extra):
            return {"id": row.id, "project_id": row.project_id, "project": row.project,
                    "key": f"{row.project_key}-{row.number:04d}", "title": row.title, "status": row.status,
                    "priority": row.priority, "assignee": row.assignee, "due_date": row.due_date, **extra}

        priority_order = case({"critical": 0, "high": 1, "normal": 2, "low": 3}, value=Task.priority)
        blocked_list = rows(blocked, TaskPlan.due_date.asc().nulls_last())
        # The open prerequisites of all listed blocked tasks in one query, not one per task.
        waiting_on: dict[UUID, list[str]] = {}
        if blocked_list:
            # Prerequisites stay within the task's project (PUT /relations enforces it), so the key is the task's own.
            key_of = {row.id: row.project_key for row in blocked_list}
            prereq = aliased(Task)
            for task_id, n in db.execute(
                select(TaskDependency.task_id, prereq.number)
                .join(prereq, prereq.id == TaskDependency.prerequisite_id)
                .where(TaskDependency.task_id.in_(key_of), prereq.status != "done")
                .order_by(prereq.number)
            ):
                waiting_on.setdefault(task_id, []).append(f"{key_of[task_id]}-{n:04d}")
        blocked_rows = [data(row, reason=row.blocker, waiting_on=waiting_on.get(row.id, [])) for row in blocked_list]

        # Count each status in the same scan as the portfolio, including projects with no tasks.
        statuses = ("inbox", "backlog", "ready", "in_progress", "verification", "done", "cancelled")
        flow_filters = {status: Task.status == status for status in statuses}
        from .core import historical_done
        portfolio = aggregates(wid, {**filters, **flow_filters, "historical_done": historical_done(), "unassigned_open": and_(Task.status.not_in(OPEN), TaskPlan.assignee.is_(None))}).add_columns(Project.key).group_by(Project.key)
        per_project = db.execute(portfolio).mappings().all()
        flow = {status: sum(row[status] for row in per_project) for status in statuses}
        totals = {key: sum(row[key] for row in per_project) for key in filters}

        # Resolve actors and task references once, using the same live projects as the totals.
        from types import SimpleNamespace
        from .activity_feed import describe, group
        projects = {p["id"]: SimpleNamespace(id=p["id"], key=p["key"], name=p["name"], workspace_id=wid)
                    for p in per_project}
        activity = []
        if projects:
            recent = list(db.scalars(select(ContextChange).where(ContextChange.project_id.in_(projects))
                                     .order_by(ContextChange.seq.desc()).limit(LIMIT * 5)))
            if recent:
                events = describe(db, projects[recent[0].project_id], recent, projects=projects)
                for entry, change in zip(events, recent, strict=True):
                    entry.update(project_id=change.project_id, project=projects[change.project_id].name)
                activity = group(events)[:LIMIT]

        actionable = and_(TaskPlan.assignee == subject, Task.status.in_(("in_progress", "ready")),
                          Project.status.in_(("active", "maintenance")), ~blocked)
        resume = rows(actionable, priority_order, TaskPlan.due_date.asc().nulls_last(), Task.status, limit=3)
        panels = {
            "focus": [data(r) for r in rows(focus, TaskPlan.due_date.asc().nulls_last(), priority_order)],
            "blocked": blocked_rows,
            "overdue": [data(r) for r in rows(overdue, TaskPlan.due_date.asc())],
            "review": [data(r) for r in rows(review, priority_order)],
        }
        # Panel previews are truncated. Compute all memberships together for the displayed IDs.
        listed = {x["id"] for items in panels.values() for x in items}
        if listed:
            flags = select(Task.id, *(filters[name].label(name) for name in panels)).outerjoin(
                TaskPlan, TaskPlan.task_id == Task.id
            ).where(Task.id.in_(listed))
            memberships = {row["id"]: [name for name in panels if row[name]] for row in db.execute(flags).mappings()}
            for name, items in panels.items():
                for x in items:
                    x["also"] = [other for other in memberships.get(x["id"], ()) if other != name]
        if panels["review"]:
            from .verification_engine import evaluate_many
            results = evaluate_many(db, [x["id"] for x in panels["review"]])
            for x in panels["review"]:
                criteria = results[x["id"]]["criteria"]
                x["chain"] = {"criteria": len(criteria), "evidenced": sum(1 for c in criteria if c["evidence"]),
                              "approved": sum(1 for c in criteria if c["passed"])}
        return {
            "unassigned_open": sum(row["unassigned_open"] for row in per_project),
            "historical_done": sum(row["historical_done"] for row in per_project),
            "today": today,
            "flow": flow,
            "counts": totals,
            "resume": [data(r) for r in resume],
            **panels,
            "activity": activity,
            "portfolio": [dict(row) for row in per_project],
        }


@router.get("/workspaces/{wid}/throughput", responses=out.returns(list[out.ThroughputWeek]))
def throughput(wid: UUID, subject: str = Depends(identity)):
    """Weekly transitions into Done, excluding initial imports and edits to completed tasks."""
    from datetime import timedelta
    today = clock.today()
    monday = today - timedelta(days=today.weekday())
    first = monday - timedelta(weeks=3)
    with session_factory()() as db:
        require_membership(db, wid, subject, READ)
        c = ContextChange
        status = c.record["status"].as_string()
        partition = (c.project_id, c.record["id"].as_string())
        previous = func.lag(status).over(partition_by=partition, order_by=c.seq)
        created = func.min(case((c.operation == "INSERT", c.recorded_at))).over(partition_by=partition)
        history = (select(c.recorded_at, created.label("started"), status.label("current_status"), previous.label("prior"))
                   .join(Project, Project.id == c.project_id)
                   .where(Project.workspace_id == wid, Project.status != "archived", c.entity == "task",
                          c.operation.in_(["INSERT", "UPDATE"])).subquery())
        weeks: list[dict[str, Any]] = [{"start": first + timedelta(weeks=i), "completed": 0} for i in range(4)]
        start = datetime.combine(first, datetime.min.time(), tzinfo=clock.zone())
        durations: list[list[float]] = [[] for _ in weeks]
        for stamp, began in db.execute(select(history.c.recorded_at,history.c.started).where(
                history.c.recorded_at >= start, history.c.current_status == "done", history.c.prior != "done")):
            week = (clock.today(stamp) - first).days // 7
            if 0 <= week < len(weeks):
                weeks[week]["completed"] += 1
                if began and began <= stamp:
                    durations[week].append((stamp-began).total_seconds() / 3600)
        for group, samples in zip(weeks, durations, strict=True):
            group["mean_hours"] = round(sum(samples)/len(samples),1) if samples else None
        return weeks
