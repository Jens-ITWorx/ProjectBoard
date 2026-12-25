"""PB-1603. Aggregate reports use shared live counters and a bounded number of queries."""
from collections import defaultdict
from typing import get_args

from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased

from . import clock
from .context_changes import ContextChange
from .core import READ, TaskStatus, get_project
from .core_models import Project, Task
from .dashboard import OPEN, aggregates, conditions
from .planning_models import Milestone, TaskPlan
from .task_details import TaskDependency
from .workspaces import workspace_access
from uuid import UUID

STATUSES = get_args(TaskStatus)


def portfolio_data(wid, subject, session_factory, offset=0, limit=None):
    with session_factory()() as db:
        _, agent = workspace_access(db, wid, subject, READ)
        filters = conditions(subject, clock.today())
        # PB-1701: the project gallery draws each project's columns, so it needs the tasks per status too.
        flow = {f"flow_{s}": Task.status == s for s in STATUSES}
        stats = aggregates(wid, {**{k: filters[k] for k in ("done", "overdue", "blocked")}, **flow}, archived=True)
        if agent is not None and agent.project_ids is not None:
            stats = stats.where(Project.id.in_([UUID(v) for v in agent.project_ids]))
        stats = stats.offset(offset).limit(limit)
        last_activity = (
            select(ContextChange.recorded_at).where(ContextChange.project_id == Project.id)
            .order_by(ContextChange.seq.desc()).limit(1).correlate(Project).scalar_subquery()
        )
        projects = db.execute(stats.add_columns(last_activity.label("last_activity"))).mappings().all()
        # First outstanding milestone, including empty milestones still awaiting planning.
        milestones = db.execute(
            select(Milestone.project_id, Milestone.name, Milestone.due_date)
            .join(Project, Project.id == Milestone.project_id)
            .outerjoin(TaskPlan, TaskPlan.milestone_id == Milestone.id)
            .outerjoin(Task, Task.id == TaskPlan.task_id)
            .where(Project.workspace_id == wid, Project.id.in_([row['id'] for row in projects]))
            .group_by(Milestone.id, Milestone.project_id, Milestone.name, Milestone.due_date)
            .having(or_(func.count(Task.id) == 0, func.count(Task.id).filter(Task.status.not_in(OPEN)) > 0))
            .order_by(Milestone.due_date.asc().nulls_last(), Milestone.name, Milestone.id)
        )
        upcoming = {}
        for pid, name, due in milestones:
            upcoming.setdefault(pid, {"name": name, "due_date": due})
        return [
            {
                **{k: v for k, v in row.items() if not k.startswith("flow_")},
                "flow": {s: row[f"flow_{s}"] for s in STATUSES},
                "milestone": upcoming.get(row["id"]),
            }
            for row in projects
        ]


def roadmap_data(pid, subject, session_factory):
    with session_factory()() as db:
        project = get_project(db, pid, subject, READ)
        milestones = list(db.scalars(select(Milestone).where(Milestone.project_id == pid)
                                     .order_by(Milestone.due_date.asc().nulls_last(), Milestone.id)))
        tasks = defaultdict(list)
        dependencies = defaultdict(list)
        prereq = aliased(Task)
        planned = aliased(TaskPlan)
        for tid, other, number, title, mid in db.execute(
            select(TaskDependency.task_id, prereq.id, prereq.number, prereq.title, planned.milestone_id)
            .join(prereq, prereq.id == TaskDependency.prerequisite_id)
            .join(Task, Task.id == TaskDependency.task_id)
            .join(TaskPlan, TaskPlan.task_id == Task.id)
            .outerjoin(planned, planned.task_id == prereq.id)
            .where(Task.project_id == pid, prereq.project_id == pid, TaskPlan.milestone_id.is_not(None),
                   Task.status.not_in(OPEN), prereq.status != "done")
            .order_by(prereq.number)
        ):
            dependencies[tid].append({"id": other, "key": f"{project.key}-{number:04d}", "title": title, "milestone_id": mid})
        for tid, title, status, mid in db.execute(
            select(Task.id, Task.title, Task.status, TaskPlan.milestone_id)
            .join(TaskPlan, TaskPlan.task_id == Task.id)
            .where(Task.project_id == pid, TaskPlan.milestone_id.is_not(None)).order_by(Task.number)
        ):
            tasks[mid].append({"id": tid, "title": title, "status": status, "waiting_on": dependencies[tid]})
        return [{"id": m.id, "name": m.name, "due_date": m.due_date, "tasks": tasks[m.id]} for m in milestones]
