"""Comments on a task (PB-1415). Members and leased agents write them; Gitea issue comments arrive through the
issue sync (issue_sync.py). Every comment is recorded in the change log (trigger), so it shows up in activity and in
the notifications of the other members, and a comment on an issue-linked task is queued for Gitea (issue_state)."""
from datetime import datetime, timezone
from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from .activity_feed import actors
from .auth import hermes, identity
from .core import READ, WRITE, get_project
from .core_models import Task
from .database import session_factory
from .issue_models import IssueSync, TaskComment
from .lease_guard import enforce_lease
from .workspaces import agent_of


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=10000)


class Author(BaseModel):
    subject: str
    name: str
    kind: str


class CommentOut(BaseModel):
    id: UUID
    task_id: UUID
    author: Author
    # Kept for API clients of the issue-sync release: member, agent or gitea, and the Gitea login.
    author_kind: str
    author_name: str | None
    body: str
    created_at: datetime
    issue_state: str | None
    own: bool


router = APIRouter(prefix="/api/v1/projects/{pid}/tasks/{tid}/comments", tags=["comments"])


def _author(c: TaskComment, names: dict) -> dict:
    if c.author:
        return names.get(c.author) or {"subject": c.author, "name": c.author, "kind": c.author_kind}
    # Written in Gitea: no ProjectBoard subject, only the Gitea login.
    login = c.author_name or "gitea"
    return {"subject": f"gitea:{login}", "name": login, "kind": c.author_kind}


def _out(c: TaskComment, names: dict, subject: str) -> dict:
    return {"id": c.id, "task_id": c.task_id, "author": _author(c, names), "author_kind": c.author_kind, "author_name": c.author_name,
            "body": c.body, "created_at": c.created_at, "issue_state": c.issue_state, "own": c.author is not None and c.author == subject}


def _task(db, pid: UUID, tid: UUID, subject: str, roles: set[str], lock: bool = False):
    project = get_project(db, pid, subject, roles, lock)
    if db.scalar(select(Task.id).where(Task.id == tid, Task.project_id == pid)) is None:
        raise HTTPException(404, "Task not found")
    return project


@router.get("", response_model=list[CommentOut])
def list_comments(pid: UUID, tid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0),
                  limit: int = Query(100, ge=1, le=100), x_task_lease: str | None = Header(None)):
    with session_factory()() as db:
        project = _task(db, pid, tid, subject, READ)
        if hermes(subject):
            # Recover complete earlier proposals only on the card this worker currently holds.
            enforce_lease(db, project, tid, subject, x_task_lease, agent_required=True)
        rows = list(db.scalars(select(TaskComment).where(TaskComment.task_id == tid)
                               .order_by(TaskComment.created_at, TaskComment.id).offset(offset).limit(limit)))
        names = actors(db, project.workspace_id, {c.author for c in rows if c.author})
        return [_out(c, names, subject) for c in rows]


@router.post("", response_model=CommentOut, status_code=201)
def add_comment(pid: UUID, tid: UUID, body: CommentIn, subject: str = Depends(identity), x_task_lease: str | None = Header(None)):
    text = body.body.strip()
    if not text:
        raise HTTPException(422, "A comment needs text")
    with session_factory()() as db, db.begin():
        project = _task(db, pid, tid, subject, WRITE, True)
        if project.status == "archived":
            raise HTTPException(409, "Project archived")
        agent = agent_of(db, project.workspace_id, subject)
        if agent is not None:
            # Agents comment only on work they hold a lease for; humans may always comment.
            enforce_lease(db, project, tid, subject, x_task_lease, agent_required=True)
        c = TaskComment(task_id=tid, author=subject, author_kind="agent" if agent is not None else "member", body=text,
                        created_at=datetime.now(timezone.utc),
                        issue_state="pending" if db.get(IssueSync, pid) is not None else None)
        db.add(c)
        db.flush()
        return _out(c, actors(db, project.workspace_id, {subject}), subject)


@router.delete("/{cid}", status_code=204)
def delete_comment(pid: UUID, tid: UUID, cid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = _task(db, pid, tid, subject, WRITE, True)
        if project.status == "archived":
            raise HTTPException(409, "Project archived")
        c = db.scalar(select(TaskComment).where(TaskComment.id == cid, TaskComment.task_id == tid))
        if c is None:
            raise HTTPException(404, "Comment not found")
        if c.author is None or c.author != subject:
            raise HTTPException(403, "Only the author can delete a comment")
        if c.issue_state in {"posting", "posted"}:
            # Already on the Gitea issue: deleting it here would leave the two out of step.
            raise HTTPException(409, "Comment already posted to Gitea")
        db.delete(c)
