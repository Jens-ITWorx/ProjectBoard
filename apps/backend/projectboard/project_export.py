"""Portable project data export, excluding access credentials and private user state."""

import json
from tempfile import SpooledTemporaryFile
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from starlette.responses import StreamingResponse

from . import responses as out
from .activity_models import RepositoryActivity
from .agent_models import Agent, AgentEvent, Lease
from .auth import identity
from .context_changes import ContextChange
from .core import get_project, project_data
from .core_models import Task
from .database import session_factory
from .integration_models import Integration, IntegrationEvent, SyncRun
from .planning_models import Milestone, RecurringSchedule, TaskPlan, TaskTemplate
from .repository_models import ProjectRepository, Repository
from .task_details import ChecklistItem, TaskDependency
from .verification_models import Criterion, Evidence, Review
from .webhook_models import WebhookDelivery
from .workspaces import require_human

router = APIRouter(prefix="/api/v1/projects/{pid}")
EXPORT_FORMAT = "projectboard-project"


def rows(model, fields, *filters):
    table = model.__table__
    columns = [table.c[field] for field in fields.split()]
    return select(*columns).where(*filters).order_by(*table.primary_key.columns)


def export_sections(project):
    pid = project.id
    tasks = select(Task.id).where(Task.project_id == pid)
    criteria = select(Criterion.id).where(Criterion.task_id.in_(tasks))
    evidence = select(Evidence.id).where(Evidence.criterion_id.in_(criteria))
    integrations = select(Integration.id).where(Integration.project_id == pid)

    agents = select(AgentEvent.agent_id).where(AgentEvent.project_id == pid)
    leases = select(Lease.agent_id).where(Lease.task_id.in_(tasks))
    repositories = select(Repository.id).join(ProjectRepository).where(
        ProjectRepository.project_id == pid, Repository.workspace_id == project.workspace_id,
    )
    templates = select(RecurringSchedule.template_id).where(RecurringSchedule.project_id == pid)
    milestones = select(Milestone.id).where(Milestone.project_id == pid)

    yield "tasks", rows(Task, "id number import_key title description status priority board_position parent_id blocker", Task.project_id == pid)
    yield "checklist", rows(ChecklistItem, "id task_id title done", ChecklistItem.task_id.in_(tasks))
    yield "dependencies", rows(TaskDependency, "task_id prerequisite_id", TaskDependency.task_id.in_(tasks), TaskDependency.prerequisite_id.in_(tasks))
    yield "milestones", rows(Milestone, "id name due_date", Milestone.project_id == pid)
    yield "task_plans", rows(TaskPlan, "task_id assignee due_date milestone_id",
        TaskPlan.task_id.in_(tasks), (TaskPlan.milestone_id.is_(None) | TaskPlan.milestone_id.in_(milestones)))
    yield "recurring_schedules", rows(RecurringSchedule, "id template_id interval_days next_due", RecurringSchedule.project_id == pid)
    yield "templates", rows(TaskTemplate, "id name tasks", TaskTemplate.id.in_(templates), TaskTemplate.workspace_id == project.workspace_id)
    yield "criteria", rows(Criterion, "id task_id description required active supersedes_id", Criterion.task_id.in_(tasks))
    yield "evidence", rows(Evidence, "id criterion_id kind reference attestation submitted_by created_at", Evidence.criterion_id.in_(criteria))
    yield "reviews", rows(Review, "id evidence_id reviewer decision note created_at", Review.evidence_id.in_(evidence))
    yield "repositories", rows(Repository, "id provider instance external_id full_name default_branch private", Repository.id.in_(repositories))
    yield "repository_activity", rows(RepositoryActivity, "repository_id kind external_id title state", RepositoryActivity.repository_id.in_(repositories))
    yield "webhook_deliveries", rows(WebhookDelivery, "repository_id delivery_id event received_at processed", WebhookDelivery.repository_id.in_(repositories))
    yield "agents", rows(Agent, "id subject permission", Agent.workspace_id == project.workspace_id, Agent.id.in_(agents) | Agent.id.in_(leases))
    yield "agent_events", rows(AgentEvent, "id agent_id task_id action note created_at", AgentEvent.project_id == pid)
    yield "leases", rows(Lease, "task_id agent_id expires_at", Lease.task_id.in_(tasks))
    yield "integrations", rows(Integration, "id source enabled", Integration.project_id == pid)
    yield "integration_events", rows(IntegrationEvent, "id integration_id external_id kind payload state attempts received_at next_attempt error", IntegrationEvent.integration_id.in_(integrations))
    yield "integration_syncs", rows(SyncRun, "id integration_id started_at finished_at state accepted", SyncRun.integration_id.in_(integrations))
    yield "activity", rows(ContextChange, "seq entity operation recorded_at", ContextChange.project_id == pid)


def write_json(file, value):
    file.write(json.dumps(jsonable_encoder(value), ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def write_archive(file, db, project):
    header = {"format": EXPORT_FORMAT, "schema_version": 1, "project": project_data(project)}
    # Append arrays incrementally so database rows never accumulate in memory.
    encoded = json.dumps(jsonable_encoder(header), ensure_ascii=False, separators=(",", ":"))
    file.write(encoded[:-1].encode("utf-8"))
    for name, query in export_sections(project):
        file.write(b",")
        write_json(file, name)
        file.write(b":[")
        with db.execute(query.execution_options(yield_per=500)) as result:
            for index, row in enumerate(result.mappings()):
                if index:
                    file.write(b",")
                item = dict(row)
                if name == "integration_events":
                    payload = item["payload"]
                    item["payload"] = {
                        field: payload[field]
                        for field in ("external_id", "kind", "title", "summary", "reference", "accepted_task_id", "accepted_by")
                        if field in payload
                    }
                write_json(file, item)
        file.write(b"]")
    file.write(b"}")


def archive_chunks(file):
    with file:
        while chunk := file.read(65536):
            yield chunk


@router.get("/export", responses=out.returns(out.ProjectExport))
def export_project(pid: UUID, subject: str = Depends(identity)):
    file = SpooledTemporaryFile(max_size=1_048_576)
    try:
        with session_factory()() as db, db.begin():
            if db.get_bind().dialect.name == "postgresql":
                # The after_begin listener already issues a query to record the actor.
                # Set both options on checkout, before the driver begins this transaction.
                db.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
            project = get_project(db, pid, subject, {"owner", "admin"})
            require_human(db, project.workspace_id, subject)
            file_name = f"projectboard-{project.key}.json"
            write_archive(file, db, project)
        size = file.tell()
        file.seek(0)
    except BaseException:
        file.close()
        raise
    return StreamingResponse(
        archive_chunks(file),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
        },
    )
