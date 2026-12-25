"""Issue-sync configuration and cross-project search. Task comments live in comments.py."""
import os
from datetime import datetime, timezone
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from . import responses as out
from .agent_models import Agent
from .auth import identity, is_delegated
from .core import READ, get_project
from .core_models import Project, Task
from .database import session_factory
from .issue_models import IssueSync, TaskIssueLink
from .models import Membership
from .repository_models import ProjectRepository, Repository
from .workspaces import require_human

router = APIRouter(prefix="/api/v1")


class IssueSyncInput(BaseModel):
    repository_id: UUID


def sync_data(db, sync):
    if sync is None:
        return {"enabled": False}
    repository = db.get(Repository, sync.repository_id)
    counts = dict(db.execute(select(TaskIssueLink.state, func.count()).where(TaskIssueLink.repository_id == sync.repository_id)
                             .join(Task, Task.id == TaskIssueLink.task_id).where(Task.project_id == sync.project_id)
                             .group_by(TaskIssueLink.state)).all())
    return {"enabled": True, "repository_id": sync.repository_id, "repository": repository.full_name if repository else None,
            "enabled_at": sync.enabled_at, "synced_at": sync.synced_at, "last_error": sync.last_error, "links": counts}


@router.get("/projects/{pid}/issue-sync", responses=out.returns(out.IssueSyncOff | out.IssueSyncOn))
def read_issue_sync(pid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        get_project(db, pid, subject, READ)
        data = sync_data(db, db.get(IssueSync, pid))
        if data["enabled"]:
            errors = db.execute(select(Task.number, TaskIssueLink.last_error).join(Task, Task.id == TaskIssueLink.task_id)
                                .where(Task.project_id == pid, TaskIssueLink.state == "error").order_by(Task.number).limit(20)).all()
            project = db.get(Project, pid)
            data["errors"] = [{"key": f"{project.key}-{number:04d}", "error": error} for number, error in errors]
        return data


@router.put("/projects/{pid}/issue-sync", responses=out.returns(out.IssueSyncOn))
def enable_issue_sync(pid: UUID, body: IssueSyncInput, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, {"owner", "admin"}, True)
        require_human(db, project.workspace_id, subject)
        if project.status == "archived":
            raise HTTPException(409, "Project archived")
        repository = db.scalar(select(Repository).join(ProjectRepository, ProjectRepository.repository_id == Repository.id)
                               .where(ProjectRepository.project_id == pid, Repository.id == body.repository_id,
                                      Repository.workspace_id == project.workspace_id))
        if repository is None:
            raise HTTPException(404, "Repository not linked to project")
        if repository.provider != "gitea" or repository.instance != os.getenv("GITEA_BASE_URL", "").rstrip("/"):
            raise HTTPException(422, "Issue sync requires a repository on the configured Gitea instance")
        other = db.scalar(select(IssueSync).where(IssueSync.repository_id == repository.id, IssueSync.project_id != pid))
        if other is not None:
            raise HTTPException(409, "Repository already synchronizes issues for another project")
        sync = db.get(IssueSync, pid)
        if sync is None or sync.repository_id != repository.id:
            if sync is not None:
                db.delete(sync)
                db.flush()
            # A new configuration starts with an initial pass over open tasks and open issues.
            sync = IssueSync(project_id=pid, repository_id=repository.id, enabled_at=datetime.now(timezone.utc))
            db.add(sync)
            db.flush()
        return sync_data(db, sync)


@router.delete("/projects/{pid}/issue-sync", status_code=204)
def disable_issue_sync(pid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, {"owner", "admin"}, True)
        require_human(db, project.workspace_id, subject)
        sync = db.get(IssueSync, pid)
        if sync is not None:
            db.delete(sync)


def like(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@router.get("/search", responses=out.returns(out.GlobalSearchOut))
def search(q: str = Query(min_length=1, max_length=200), subject: str = Depends(identity), limit: int = Query(20, ge=1, le=50)):
    """Search task and project titles and keys within the caller's grants."""
    query = q.strip()
    if not query:
        raise HTTPException(422, "Query required")
    with session_factory()() as db:
        delegated = is_delegated(subject)
        grants = db.execute(select(Membership.workspace_id, Agent.permission, Agent.project_ids)
                            .outerjoin(Agent, (Agent.workspace_id == Membership.workspace_id) & (Agent.subject == Membership.subject))
                            .where(Membership.subject == subject)).all()
        scopes = []
        for workspace_id, permission, project_ids in grants:
            if permission == "disabled" or (delegated and permission is None):
                continue
            condition = Project.workspace_id == workspace_id
            if project_ids is not None:
                condition = condition & Project.id.in_([UUID(value) for value in project_ids])
            scopes.append(condition)
        if not scopes:
            return {"results": []}
        pattern = like(query)
        results = []
        for project in db.scalars(select(Project).where(or_(*scopes), or_(Project.name.ilike(pattern, escape="\\"), Project.key.ilike(pattern, escape="\\")))
                                  .order_by(Project.key, Project.id).limit(limit)):
            results.append({"type": "project", "id": project.id, "project_id": project.id, "workspace_id": project.workspace_id,
                            "key": project.key, "title": project.name, "status": project.status})
        number = None
        if "-" in query:
            prefix, _, suffix = query.rpartition("-")
            if suffix.isdigit():
                number = (prefix.upper(), int(suffix))
        task_match = Task.title.ilike(pattern, escape="\\")
        if number is not None:
            task_match = or_(task_match, (Project.key == number[0]) & (Task.number == number[1]))
        rows = db.execute(select(Task, Project).join(Project, Project.id == Task.project_id).where(or_(*scopes), task_match)
                          .order_by(Task.status.in_(["done", "cancelled"]), Project.key, Task.number).limit(max(0, limit - len(results)))).all()
        for task, project in rows:
            results.append({"type": "task", "id": task.id, "project_id": project.id, "workspace_id": project.workspace_id,
                            "key": f"{project.key}-{task.number:04d}", "title": task.title, "status": task.status})
        return {"results": results}
