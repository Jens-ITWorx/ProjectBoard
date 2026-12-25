"""PB-1604: bounded cross-project reads for shortcuts and notifications."""
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select

from . import responses as out
from .activity_feed import describe, group
from .auth import identity
from .context_changes import ContextChange as Change
from .core import READ
from .core_models import Project, Task
from .database import session_factory
from .ux_models import NotificationCursor as Cursor, NotificationRead as Mark
from .workspaces import require_membership

router = APIRouter(prefix="/api/v1")


@router.get("/workspaces/{wid}/shortcuts", responses=out.returns(list[out.ShortcutOut]))
def shortcuts(wid: UUID, ids: list[UUID] = Query(max_length=100), subject: str = Depends(identity)):
    """Resolve references from local preferences without trusting them or fetching full task lists."""
    with session_factory()() as db:
        require_membership(db, wid, subject, READ)
        rows = db.execute(select(Task.id, Task.title, Task.number, Project.id, Project.key)
                          .join(Project, Project.id == Task.project_id)
                          .where(Project.workspace_id == wid, Task.id.in_(ids)))
        return [{"id": tid, "title": title, "project_id": pid, "key": f"{key}-{number:04d}"}
                for tid, title, number, pid, key in rows]


@router.get("/workspaces/{wid}/notifications", responses=out.returns(out.WorkspaceNotifications))
def notifications(wid: UUID, before: int | None = None, subject: str = Depends(identity)):
    with session_factory()() as db:
        require_membership(db, wid, subject, READ)
        q = (select(Change, Project).join(Project, Project.id == Change.project_id)
             .outerjoin(Cursor, and_(Cursor.project_id == Project.id, Cursor.subject == subject))
             .where(Project.workspace_id == wid, Change.seq > func.coalesce(Cursor.seen_seq, 0),
                    or_(Change.actor.is_(None), Change.actor != subject),
                    ~select(Mark.seq).where(Mark.project_id == Project.id, Mark.subject == subject,
                                             Mark.seq == Change.seq).exists()))
        if before is not None:
            q = q.where(Change.seq < before)
        page = db.execute(q.order_by(Change.seq.desc()).limit(101)).all()
        projects = {p.id: p for _, p in page}
        rows = [r for r, _ in page[:100]]
        items = []
        if rows:
            events = describe(db, projects[rows[0].project_id], rows, projects=projects)
            for e, row in zip(events, rows, strict=True):
                project = projects[row.project_id]
                e.update(project_id=project.id, project=project.name)
            items = group(events)
        return {"events": items, "next": rows[-1].seq if len(page) > 100 else None}
