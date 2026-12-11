from uuid import UUID
from fastapi import APIRouter,Depends,Query
from sqlalchemy import select,or_
from .auth import identity
from .database import session_factory
from .core import READ,get_project
from .workspaces import require_membership
from .core_models import Project,Task
from .repository_models import Repository
from .context_changes import ContextChange
router=APIRouter(prefix="/api/v1")

@router.get("/workspaces/{wid}/search")
def search(wid:UUID,q:str=Query(min_length=2,max_length=200),subject:str=Depends(identity)):
    pattern="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        projects=db.scalars(select(Project).where(Project.workspace_id==wid,or_(Project.name.ilike(pattern,escape="\\"),Project.key.ilike(pattern,escape="\\"))).order_by(Project.name,Project.id).limit(30))
        result=[{"kind":"project","id":p.id,"project_id":p.id,"title":p.name} for p in projects]
        tasks=db.execute(select(Task,Project).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,or_(Task.title.ilike(pattern,escape="\\"),Task.description.ilike(pattern,escape="\\"))).order_by(Task.id).limit(30))
        result.extend({"kind":"task","id":t.id,"project_id":p.id,"title":f"{p.key}-{t.number:04d} · {t.title}"} for t,p in tasks)
        repos=db.scalars(select(Repository).where(Repository.workspace_id==wid,Repository.full_name.ilike(pattern,escape="\\")).order_by(Repository.full_name).limit(30))
        result.extend({"kind":"repository","id":r.id,"project_id":None,"title":r.full_name} for r in repos)
        from .verification_models import Evidence,Criterion
        evidence=db.execute(select(Evidence,Task,Project).join(Criterion,Criterion.id==Evidence.criterion_id).join(Task,Task.id==Criterion.task_id).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,Evidence.reference.ilike(pattern,escape="\\")).order_by(Evidence.id).limit(30))
        result.extend({"kind":"evidence","id":e.id,"task_id":t.id,"project_id":p.id,"title":e.kind+" · "+e.reference[:200]} for e,t,p in evidence)
        return result

@router.get("/projects/{pid}/activity")
def activity(pid:UUID,before:int|None=None,subject:str=Depends(identity)):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        q=select(ContextChange).where(ContextChange.project_id==pid)
        if before is not None:q=q.where(ContextChange.seq<before)
        rows=list(db.scalars(q.order_by(ContextChange.seq.desc()).limit(101)))
        return {"events":[{"seq":r.seq,"entity":r.entity,"operation":r.operation,"recorded_at":r.recorded_at} for r in rows[:100]],"next":rows[99].seq if len(rows)>100 else None}

@router.get("/projects/{pid}/notifications")
def notifications(pid:UUID,subject:str=Depends(identity)):
    from .ux_models import NotificationCursor,NotificationRead
    from sqlalchemy import func
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        cursor=db.get(NotificationCursor,(pid,subject))
        seen=cursor.seen_seq if cursor else 0
        q=select(ContextChange).where(ContextChange.project_id==pid,ContextChange.seq>seen,~select(NotificationRead.seq).where(NotificationRead.project_id==pid,NotificationRead.subject==subject,NotificationRead.seq==ContextChange.seq).exists())
        rows=list(db.scalars(q.order_by(ContextChange.seq.desc()).limit(100)))
        return {"unread":db.scalar(select(func.count()).select_from(q.subquery())),"events":[{"seq":r.seq,"entity":r.entity,"operation":r.operation} for r in rows]}

@router.post("/projects/{pid}/notifications/read")
def mark_read(pid:UUID,subject:str=Depends(identity)):
    from .ux_models import NotificationCursor
    from sqlalchemy import func
    from sqlalchemy.dialects.postgresql import insert
    with session_factory()() as db,db.begin():
        get_project(db,pid,subject,READ)
        seen=db.scalar(select(func.max(ContextChange.seq)).where(ContextChange.project_id==pid)) or 0
        stmt=insert(NotificationCursor).values(project_id=pid,subject=subject,seen_seq=seen)
        db.execute(stmt.on_conflict_do_update(index_elements=["project_id","subject"],set_={"seen_seq":func.greatest(NotificationCursor.seen_seq,seen)}))
        return {"seen_seq":seen}

from pydantic import BaseModel
from fastapi import HTTPException
from .core import WRITE, TaskStatus, ensure_task_status
from .workspaces import require_human
from .lease_guard import enforce_lease

class BoardMove(BaseModel):
    direction: int


class BoardPlacement(BaseModel):
    from_status: TaskStatus
    status: TaskStatus
    before_task_id: UUID | None = None


@router.put("/projects/{pid}/tasks/{tid}/board-placement")
def place_on_board(pid: UUID, tid: UUID, placement: BoardPlacement, subject: str = Depends(identity)):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, WRITE, lock=True)
        require_human(db, project.workspace_id, subject)
        if project.status == "archived":
            raise HTTPException(409, "Project archived")
        task = db.scalar(select(Task).where(Task.project_id == pid, Task.id == tid))
        if task is None:
            raise HTTPException(404, "Task not found")
        if task.status != placement.from_status:
            raise HTTPException(409, "Task status changed. Refresh the board and try again.")
        if task.status != placement.status:
            ensure_task_status(db, task, placement.status)

        rows = list(db.scalars(
            select(Task).where(Task.project_id == pid, Task.status == placement.status, Task.id != tid)
            .order_by(Task.board_position.asc().nulls_last(), Task.number)
        ))
        ids = [row.id for row in rows]
        if placement.before_task_id is not None and placement.before_task_id not in ids:
            raise HTTPException(409, "Drop position changed. Refresh the board and try again.")
        index = ids.index(placement.before_task_id) if placement.before_task_id is not None else len(rows)
        rows.insert(index, task)
        enforce_lease(db, project, task.id, subject, None)
        for position, row in enumerate(rows):
            if row.board_position != position:
                if row.id != task.id:
                    enforce_lease(db, project, row.id, subject, None)
                row.board_position = position
        task.status = placement.status
        return {"status": task.status, "task_ids": [row.id for row in rows]}

@router.put("/projects/{pid}/tasks/{tid}/board-position")
def reorder(pid:UUID,tid:UUID,body:BoardMove,subject:str=Depends(identity)):
    if body.direction not in (-1,1):raise HTTPException(422,"Invalid direction")
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived":raise HTTPException(409,"Project archived")
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        if t is None:raise HTTPException(404,"Task not found")
        rows=list(db.scalars(select(Task).where(Task.project_id==pid,Task.status==t.status).order_by(Task.board_position.asc().nulls_last(),Task.number)))
        index=next(i for i,row in enumerate(rows) if row.id==tid)
        target=index+body.direction
        if not 0<=target<len(rows):return {"moved":False}
        for row in rows:enforce_lease(db,p,row.id,subject,None)
        rows[index],rows[target]=rows[target],rows[index]
        for i,row in enumerate(rows):row.board_position=i
        return {"moved":True}

@router.post("/projects/{pid}/notifications/{seq}/read")
def read_one(pid:UUID,seq:int,subject:str=Depends(identity)):
    from .ux_models import NotificationRead
    from sqlalchemy.dialects.postgresql import insert
    with session_factory()() as db,db.begin():
        get_project(db,pid,subject,READ)
        if db.scalar(select(ContextChange.seq).where(ContextChange.project_id==pid,ContextChange.seq==seq)) is None:raise HTTPException(404,"Event not found")
        db.execute(insert(NotificationRead).values(project_id=pid,subject=subject,seq=seq).on_conflict_do_nothing())
        return {"read":True}
