"""Durable recurring template schedules, processed from the background worker."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import responses as out
from .auth import identity
from .core import READ, WRITE, get_project
from .recurring_worker import SCHEDULE_CLAIM, instantiate_tasks  # noqa: F401
from .recurring_worker import process_one as run_recurring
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


@router.get("", responses=out.returns(list[out.ScheduleOut]))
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


@router.post("", status_code=201, responses=out.returns(out.ScheduleOut, 201))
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
    return run_recurring(today, factory=session_factory)
