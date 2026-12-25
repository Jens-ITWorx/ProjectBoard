from uuid import UUID
from fastapi import APIRouter,Depends,Query
from sqlalchemy import func,select,or_,update
from . import responses as out
from .auth import identity
from .database import session_factory
from .core import READ,get_project,BOARD_GAP,TaskStatus,status_gates
from .workspaces import require_membership
from .core_models import Project,Task
from .repository_models import Repository
from .context_changes import ContextChange
from . import ux_models  # noqa: F401  (tables for the notification cursor and read marks)
router=APIRouter(prefix="/api/v1")

@router.get("/workspaces/{wid}/search", responses=out.returns(list[out.SearchHit]))
def search(wid:UUID,q:str=Query(min_length=1,max_length=200),project:UUID|None=None,subject:str=Depends(identity)):
    """Projects, tasks, repositories and evidence matching q. PB-1406: a task key (WEB-0003, web-3, web3; or 3 and 0003
    within `project`) is listed first with exact=true."""
    import re
    q=q.strip()
    pattern="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        exact=[]
        key=re.fullmatch(r"([A-Za-z][A-Za-z0-9]*?)-?0*(\d{1,9})",q)
        number=re.fullmatch(r"#?0*(\d{1,9})",q)
        if key or (number and project):
            where=[Project.workspace_id==wid,Task.number==int((key or number).group(2 if key else 1))]
            where.append(func.upper(Project.key)==key.group(1).upper() if key else Project.id==project)
            exact=[{"kind":"task","id":t.id,"project_id":p.id,"title":f"{p.key}-{t.number:04d} · {t.title}","exact":True}
                   for t,p in db.execute(select(Task,Project).join(Project,Project.id==Task.project_id).where(*where).limit(5))]
        if len(q)<2: return exact
        projects=db.scalars(select(Project).where(Project.workspace_id==wid,or_(Project.name.ilike(pattern,escape="\\"),Project.key.ilike(pattern,escape="\\"))).order_by(Project.name,Project.id).limit(30))
        result=exact+[{"kind":"project","id":p.id,"project_id":p.id,"title":p.name} for p in projects]
        tasks=db.execute(select(Task,Project).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,or_(Task.title.ilike(pattern,escape="\\"),Task.description.ilike(pattern,escape="\\"))).order_by(Task.id).limit(30))
        seen={e["id"] for e in exact}
        result.extend({"kind":"task","id":t.id,"project_id":p.id,"title":f"{p.key}-{t.number:04d} · {t.title}"} for t,p in tasks if t.id not in seen)
        repos=db.scalars(select(Repository).where(Repository.workspace_id==wid,Repository.full_name.ilike(pattern,escape="\\")).order_by(Repository.full_name).limit(30))
        result.extend({"kind":"repository","id":r.id,"project_id":None,"title":r.full_name} for r in repos)
        from .verification_models import Evidence,Criterion
        evidence=db.execute(select(Evidence,Task,Project).join(Criterion,Criterion.id==Evidence.criterion_id).join(Task,Task.id==Criterion.task_id).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,Evidence.reference.ilike(pattern,escape="\\")).order_by(Evidence.id).limit(30))
        result.extend({"kind":"evidence","id":e.id,"task_id":t.id,"project_id":p.id,"title":e.kind+" · "+e.reference[:200]} for e,t,p in evidence)
        return result

@router.get("/projects/{pid}/activity", responses=out.returns(out.ActivityPage))
def activity(pid:UUID,before:int|None=None,task:UUID|None=None,subject:str=Depends(identity)):
    with session_factory()() as db:
        project=get_project(db,pid,subject,READ)
        q=select(ContextChange).where(ContextChange.project_id==pid)
        if task is not None:
            # One task's history: the task row itself and rows that point at it (checklist, relations, plan, criteria).
            from sqlalchemy import and_, or_
            q=q.where(or_(and_(ContextChange.entity=="task",ContextChange.record["id"].as_string()==str(task)),ContextChange.record["task_id"].as_string()==str(task)))
        if before is not None:q=q.where(ContextChange.seq<before)
        rows=list(db.scalars(q.order_by(ContextChange.seq.desc()).limit(101)))
        # PB-1302: readable entries (actor, task key and title, changed fields) instead of table and operation.
        # PB-1407: quick successive edits of one task are merged, and each entry says whether it is unread for you.
        from .activity_feed import describe,group
        page=rows[:100]
        unread=unread_seqs(db,pid,subject,page)
        events=describe(db,project,page)
        for e in events:e["unread"]=e["seq"] in unread
        return {"events":group(events),"next":rows[99].seq if len(rows)>100 else None}

UNREAD_SCAN=500


def unread_query(db,pid,subject):
    """Changes after the read cursor, not marked read, and made by someone else (PB-1407: your own work is never news)."""
    from .ux_models import NotificationCursor,NotificationRead
    cursor=db.get(NotificationCursor,(pid,subject))
    seen=cursor.seen_seq if cursor else 0
    return select(ContextChange).where(ContextChange.project_id==pid,ContextChange.seq>seen,
        or_(ContextChange.actor.is_(None),ContextChange.actor!=subject),
        ~select(NotificationRead.seq).where(NotificationRead.project_id==pid,NotificationRead.subject==subject,NotificationRead.seq==ContextChange.seq).exists())


def unread_seqs(db,pid,subject,rows):
    if not rows:return set()
    return set(db.scalars(unread_query(db,pid,subject).with_only_columns(ContextChange.seq).where(ContextChange.seq.in_([r.seq for r in rows]))))


@router.get("/projects/{pid}/notifications", responses=out.returns(out.UnreadOut))
def notifications(pid:UUID,subject:str=Depends(identity)):
    """PB-1407: `unread` counts readable items as the activity list shows them (quiet bookkeeping rows left out, quick
    edits of one task merged), up to the newest 500 changes; `more` is true when there may be further unread items."""
    from .activity_feed import describe,group
    with session_factory()() as db:
        project=get_project(db,pid,subject,READ)
        rows=list(db.scalars(unread_query(db,pid,subject).order_by(ContextChange.seq.desc()).limit(UNREAD_SCAN)))
        items=group(describe(db,project,rows))
        return {"unread":len(items),"more":len(rows)==UNREAD_SCAN,"events":[{"seq":e["seq"],"seqs":e["seqs"],"entity":e["entity"],"operation":e["operation"]} for e in items]}

@router.post("/projects/{pid}/notifications/read", responses=out.returns(out.SeenOut))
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

from pydantic import BaseModel, Field
from fastapi import HTTPException
from .core import WRITE, TaskStatus, ensure_task_status
from .workspaces import require_human
from .lease_guard import enforce_lease

class BoardMove(BaseModel):
    """Either one step up/down (`direction`), or a drop: place the task before `before` (null: at the end)."""
    direction: int|None = None
    before: UUID|None = None
    status: TaskStatus | None = None
    expected_status: TaskStatus | None = None

def board_slot(order,positions,tid):
    """Position for tid between its new neighbours, or None when the column must be spaced out first."""
    i=order.index(tid)
    before=positions[order[i-1]] if i>0 else None
    after=positions[order[i+1]] if i+1<len(order) else None
    if i>0 and before is None or i+1<len(order) and after is None:return None
    if before is None and after is None:return 0
    if before is None:return after-BOARD_GAP
    if after is None:return before+BOARD_GAP
    return (before+after)//2 if after-before>1 else None



class BoardPlacement(BaseModel):
    from_status: TaskStatus
    status: TaskStatus
    before_task_id: UUID | None = None


@router.put("/projects/{pid}/tasks/{tid}/board-placement", responses=out.returns(out.BoardColumn))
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
        # Same spacing as board-position (PB-1203), so both move endpoints can work on one column.
        for position, row in enumerate(rows):
            if row.board_position != position * BOARD_GAP:
                if row.id != task.id:
                    enforce_lease(db, project, row.id, subject, None)
                row.board_position = position * BOARD_GAP
        completing = placement.status == "done" and task.status != "done"
        task.status = placement.status
        if completing:
            # Every way to finish a task creates the next occurrence of a repeating one.
            from .recurrence import on_completion
            on_completion(db, project, task)
        return {"status": task.status, "task_ids": [row.id for row in rows]}

@router.put("/projects/{pid}/tasks/{tid}/board-position", responses=out.returns(out.MovedOut))
def reorder(pid:UUID,tid:UUID,body:BoardMove,subject:str=Depends(identity)):
    stepping="direction" in body.model_fields_set
    if stepping and body.direction not in (-1,1):raise HTTPException(422,"Invalid direction")
    if not stepping and "before" not in body.model_fields_set:raise HTTPException(422,"Give direction or before")
    if body.before==tid:raise HTTPException(422,"A task cannot be placed before itself")
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived":raise HTTPException(409,"Project archived")
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        if t is None:raise HTTPException(404,"Task not found")
        enforce_lease(db,p,tid,subject,None)
        # PB-1602: one atomic update for a cross-column drop. Never echo another editor's task fields.
        if body.expected_status is not None and body.expected_status != t.status:
            raise HTTPException(409, "Task changed")
        changing = body.status is not None and body.status != t.status
        if changing:
            if stepping or body.expected_status is None:
                raise HTTPException(422, "Give expected_status and before for a status change")
            status_gates(db, t, body.status)
        # Read only ids and positions of the destination column. Validate the target before writing.
        rows=list(db.execute(select(Task.id,Task.board_position).where(Task.project_id==pid,Task.status==(body.status or t.status)).order_by(Task.board_position.asc().nulls_last(),Task.number)))
        order=[row.id for row in rows]
        if stepping:
            index=order.index(tid)
            target=index+body.direction
            if not 0<=target<len(order):return {"moved":False}
            order[index],order[target]=order[target],order[index]
        else:
            if not changing: order.remove(tid)
            if body.before is None:order.append(tid)
            else:
                if body.before not in order:raise HTTPException(409,"Target is not in the same project column")
                order.insert(order.index(body.before),tid)
        positions={row.id:row.board_position for row in rows}
        place=board_slot(order,positions,tid)
        if place is None:
            # No gap left, or neighbours never placed: space the whole column out once.
            for i,row_id in enumerate(order):
                if row_id == tid:
                    place = i * BOARD_GAP
                elif positions[row_id]!=i*BOARD_GAP:
                    db.execute(update(Task).where(Task.id==row_id).values(board_position=i*BOARD_GAP))
        t.board_position = place
        if changing:
            t.status = body.status
            if t.status == "done":
                from .recurrence import on_completion
                on_completion(db, p, t)
        return {"moved":True}

@router.post("/projects/{pid}/notifications/{seq}/read", responses=out.returns(out.ReadOut))
def read_one(pid:UUID,seq:int,subject:str=Depends(identity)):
    from .ux_models import NotificationRead
    from sqlalchemy.dialects.postgresql import insert
    with session_factory()() as db,db.begin():
        get_project(db,pid,subject,READ)
        if db.scalar(select(ContextChange.seq).where(ContextChange.project_id==pid,ContextChange.seq==seq)) is None:raise HTTPException(404,"Event not found")
        db.execute(insert(NotificationRead).values(project_id=pid,subject=subject,seq=seq).on_conflict_do_nothing())
        return {"read":True}


class ReadItems(BaseModel):
    seqs: list[int] = Field(min_length=1, max_length=500)


@router.post("/projects/{pid}/notifications/read-items", responses=out.returns(out.ReadCount))
def read_items(pid:UUID,body:ReadItems,subject:str=Depends(identity)):
    """PB-1407: mark every change behind one merged activity entry as read in one request."""
    from .ux_models import NotificationRead
    from sqlalchemy.dialects.postgresql import insert
    with session_factory()() as db,db.begin():
        get_project(db,pid,subject,READ)
        found=set(db.scalars(select(ContextChange.seq).where(ContextChange.project_id==pid,ContextChange.seq.in_(body.seqs))))
        if not found:raise HTTPException(404,"Event not found")
        db.execute(insert(NotificationRead).values([{"project_id":pid,"subject":subject,"seq":s} for s in sorted(found)]).on_conflict_do_nothing())
        return {"read":len(found)}


@router.get("/projects/{pid}/features", responses=out.returns(out.FeaturesOut))
def features(pid:UUID,subject:str=Depends(identity)):
    """PB-1410: which optional areas this project uses, so the menu shows them as top items only once they matter."""
    from sqlalchemy import func
    from .agent_models import Agent
    from .integration_models import Integration
    from .repository_models import ProjectRepository
    with session_factory()() as db:
        project=get_project(db,pid,subject,READ)
        return {
            "repositories":db.scalar(select(func.count()).select_from(ProjectRepository).where(ProjectRepository.project_id==pid)) or 0,
            "agents":db.scalar(select(func.count()).select_from(Agent).where(Agent.workspace_id==project.workspace_id)) or 0,
            "integrations":db.scalar(select(func.count()).select_from(Integration).where(Integration.project_id==pid,Integration.enabled.is_(True))) or 0,
        }
