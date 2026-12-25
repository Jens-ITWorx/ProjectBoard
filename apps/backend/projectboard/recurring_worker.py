"""Serial recurrence processing shared by the API and worker entry points."""
from datetime import date, timedelta
from sqlalchemy import bindparam, select
from .database import session_factory
from . import clock, models  # noqa: F401  register workspace FK
from .core_models import Project, Task
from .planning_models import RecurringSchedule, TaskTemplate
from .worker_inputs import TaskCreate


def instantiate_tasks(db, project: Project, template: TaskTemplate, *, collect=True) -> list[Task]:
    tasks = []
    for row in template.tasks:
        task = Task(project_id=project.id, number=project.next_task_number, **TaskCreate.model_validate(row).model_dump())
        project.next_task_number += 1
        db.add(task)
        if collect:
            tasks.append(task)
    db.flush()
    return tasks


SCHEDULE_CLAIM = (
    select(RecurringSchedule)
    .join(Project, Project.id == RecurringSchedule.project_id)
    .join(TaskTemplate, (TaskTemplate.id == RecurringSchedule.template_id) & (TaskTemplate.workspace_id == Project.workspace_id))
    .where(RecurringSchedule.next_due <= bindparam("due_date"), Project.status.not_in(("archived", "paused")))
    .order_by(RecurringSchedule.next_due, RecurringSchedule.id)
    .limit(1)
    .with_for_update(of=RecurringSchedule, skip_locked=True)
)


def process_one(today: date | None = None, *, factory=session_factory) -> bool:
    # The workspace's own date, as everywhere else (PB-1405); the UTC date is a day behind just after midnight.
    today = today or clock.today()
    with factory()() as db, db.begin():
        schedule = db.scalar(SCHEDULE_CLAIM, {"due_date": today})
        if schedule is None:
            return False
        project = db.scalar(select(Project).where(Project.id == schedule.project_id).with_for_update())
        if project.status in {"archived", "paused"}:
            return False
        template = db.get(TaskTemplate, schedule.template_id)
        instantiate_tasks(db, project, template, collect=False)
        periods = (today - schedule.next_due).days // schedule.interval_days + 1
        schedule.next_due += timedelta(days=periods * schedule.interval_days)
        return True
