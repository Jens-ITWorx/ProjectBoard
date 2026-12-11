"""Durable recurring template schedules, processed from the background worker."""

from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .auth import identity
from .core import READ, WRITE, TaskCreate, get_project
from .core_models import Project, Task
from .database import session_factory
from .planning_models import RecurringSchedule, TaskTemplate
from .workspaces import require_human

router = APIRouter(prefix="/api/v1/projects/{pid}/recurring")


class ScheduleInput(BaseModel):
    template_id: UUID
    interval_days: int = Field(ge=1, le=365)
    next_due: date = Field(le=date(9998, 12, 31))


def schedule_data(schedule: RecurringSchedule):
    return {
        "id": schedule.id,
        "template_id": schedule.template_id,
        "interval_days": schedule.interval_days,
        "next_due": schedule.next_due,
    }


def instantiate_tasks(db, project: Project, template: TaskTemplate) -> list[Task]:
    tasks = []
    for row in template.tasks:
        task = Task(project_id=project.id, number=project.next_task_number, **TaskCreate.model_validate(row).model_dump())
        project.next_task_number += 1
        db.add(task)
        tasks.append(task)
    db.flush()
    return tasks


@router.get("")
def schedules(pid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0)):
    with session_factory()() as db:
        get_project(db, pid, subject, READ)
        return [
            schedule_data(schedule)
            for schedule in db.scalars(
                select(RecurringSchedule).where(RecurringSchedule.project_id == pid)
                .order_by(RecurringSchedule.next_due, RecurringSchedule.id).offset(offset).limit(100)
            )
        ]


@router.post("", status_code=201)
def add_schedule(pid: UUID, body: ScheduleInput, subject: str = Depends(identity)):
    try:
        with session_factory()() as db, db.begin():
            project = get_project(db, pid, subject, WRITE)
            require_human(db, project.workspace_id, subject)
            if project.status == "archived":
                raise HTTPException(409, "Project archived")
            template = db.scalar(
                select(TaskTemplate)
                .where(TaskTemplate.id == body.template_id, TaskTemplate.workspace_id == project.workspace_id)
                .with_for_update()
            )
            if template is None:
                raise HTTPException(404, "Template not found")
            schedule = RecurringSchedule(project_id=pid, **body.model_dump())
            db.add(schedule)
            db.flush()
            return schedule_data(schedule)
    except IntegrityError:
        raise HTTPException(409, "Template already scheduled for this project") from None


@router.delete("/{schedule_id}", status_code=204)
def remove_schedule(pid: UUID, schedule_id: UUID, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, WRITE)
        require_human(db, project.workspace_id, subject)
        schedule = db.scalar(
            select(RecurringSchedule)
            .where(RecurringSchedule.project_id == pid, RecurringSchedule.id == schedule_id)
            .with_for_update()
        )
        if schedule is None:
            raise HTTPException(404, "Schedule not found")
        db.delete(schedule)


def process_one(today: date | None = None) -> bool:
    today = today or datetime.now(timezone.utc).date()
    with session_factory()() as db, db.begin():
        schedule = db.scalar(
            select(RecurringSchedule)
            .join(Project, Project.id == RecurringSchedule.project_id)
            .join(TaskTemplate, (TaskTemplate.id == RecurringSchedule.template_id) & (TaskTemplate.workspace_id == Project.workspace_id))
            .where(RecurringSchedule.next_due <= today, Project.status.not_in(("archived", "paused")))
            .order_by(RecurringSchedule.next_due, RecurringSchedule.id)
            .limit(1)
            .with_for_update(of=RecurringSchedule, skip_locked=True)
        )
        if schedule is None:
            return False
        project = db.scalar(select(Project).where(Project.id == schedule.project_id).with_for_update())
        if project.status in {"archived", "paused"}:
            return False
        template = db.get(TaskTemplate, schedule.template_id)
        instantiate_tasks(db, project, template)
        periods = (today - schedule.next_due).days // schedule.interval_days + 1
        schedule.next_due += timedelta(days=periods * schedule.interval_days)
        return True
