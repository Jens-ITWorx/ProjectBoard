from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Header
from . import responses as out
from .lease_guard import enforce_lease
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from .auth import identity
from .database import session_factory
from .core import get_project, readiness, READ, WRITE
from .core_models import Project, Task
from .responses import ChecklistOut, LinkedTask
from .task_details import ChecklistItem, TaskDependency
from .workspaces import require_human

router=APIRouter(prefix="/api/v1/projects/{pid}/tasks/{tid}")

class Item(BaseModel):
    title:str=Field(min_length=1,max_length=300)
    done:bool=False

class ItemCompletion(BaseModel):
    done: bool

class RelationFields(BaseModel):
    parent_id:UUID|None=None
    blocker:str|None=Field(default=None,max_length=2000)
    prerequisites:list[UUID]=Field(default_factory=list,max_length=100)

class Relations(RelationFields):
    expected: RelationFields | None = None

class Readiness(BaseModel):
    blocker:str|None
    open_prerequisites:list[LinkedTask]
    unverified_criteria:int
    open_checklist:int
    open_subtasks:list[LinkedTask]
    can_start:bool
    can_finish:bool

class TaskDetails(BaseModel):
    parent_id:UUID|None
    blocker:str|None
    prerequisites:list[UUID]
    parent:LinkedTask|None
    prerequisite_tasks:list[LinkedTask]
    subtasks:list[LinkedTask]
    checklist:list[ChecklistOut]
    readiness:Readiness

def task(db,pid,tid,subject,write=False,token=None):
    p=get_project(db,pid,subject,WRITE if write else READ,write)
    if write and p.status=="archived":
        raise HTTPException(409,"Project archived")
    t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
    if t is None:
        raise HTTPException(404,"Task not found")
    if write: enforce_lease(db,p,tid,subject,token)
    return t

def people_only(db,pid,subject):
    """Relations, blockers and the wording of the checklist decide when a task may finish, so they are not an agent's
    to change, also not while it holds the lease. An agent adds items and ticks them."""
    require_human(db,db.scalar(select(Project.workspace_id).where(Project.id==pid)),subject)

def item_data(i):
    return {"id":i.id,"title":i.title,"done":i.done}

@router.get("/details",response_model=TaskDetails)
def details(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        t=task(db,pid,tid,subject)
        key=db.scalar(select(Project.key).where(Project.id==pid))
        linked=lambda x:{"id":x.id,"key":f"{key}-{x.number:04d}","title":x.title,"status":x.status}
        prerequisites=list(db.scalars(select(Task).join(TaskDependency,TaskDependency.prerequisite_id==Task.id).where(TaskDependency.task_id==tid).order_by(Task.number)))
        parent=db.get(Task,t.parent_id) if t.parent_id else None
        return {"parent_id":t.parent_id,"blocker":t.blocker,"prerequisites":[x.id for x in prerequisites],
                "parent":linked(parent) if parent else None,
                "prerequisite_tasks":[linked(x) for x in prerequisites],
                "subtasks":[linked(x) for x in db.scalars(select(Task).where(Task.parent_id==tid).order_by(Task.number))],
                "checklist":[item_data(i) for i in db.scalars(select(ChecklistItem).where(ChecklistItem.task_id==tid).order_by(*ChecklistItem.in_order()))],
                "readiness":readiness(db,t)}

@router.post("/checklist",status_code=201, responses=out.returns(out.ChecklistOut, 201))
def add_item(pid:UUID,tid:UUID,body:Item,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        task(db,pid,tid,subject,True,x_task_lease)
        i=ChecklistItem(task_id=tid,**body.model_dump())
        db.add(i)
        db.flush()
        return item_data(i)

@router.put("/checklist/{iid}", responses=out.returns(out.ChecklistOut))
def edit_item(pid:UUID,tid:UUID,iid:UUID,body:Item,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        task(db,pid,tid,subject,True,x_task_lease)
        i=db.scalar(select(ChecklistItem).where(ChecklistItem.id==iid,ChecklistItem.task_id==tid))
        if i is None: raise HTTPException(404,"Item not found")
        if body.title!=i.title: people_only(db,pid,subject)
        i.title=body.title
        i.done=body.done
        return item_data(i)


@router.patch("/checklist/{iid}", responses=out.returns(out.ChecklistOut))
def check_item(pid: UUID, tid: UUID, iid: UUID, body: ItemCompletion, subject: str = Depends(identity), x_task_lease: str | None = Header(None)):
    with session_factory()() as db, db.begin():
        row = task(db, pid, tid, subject, True, x_task_lease)
        if row.status in {"done", "cancelled"}:
            raise HTTPException(409, "Task closed")
        item = db.scalar(select(ChecklistItem).where(ChecklistItem.id == iid, ChecklistItem.task_id == tid))
        if item is None:
            raise HTTPException(404, "Item not found")
        item.done = body.done
        return item_data(item)

@router.delete("/checklist/{iid}",status_code=204)
def delete_item(pid:UUID,tid:UUID,iid:UUID,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        task(db,pid,tid,subject,True,x_task_lease)
        people_only(db,pid,subject)
        i=db.scalar(select(ChecklistItem).where(ChecklistItem.id==iid,ChecklistItem.task_id==tid))
        if i is None: raise HTTPException(404,"Item not found")
        db.delete(i)

def reaches(db,source,target,start,goal,*where):
    """True when following source -> target edges from `start` arrives at `goal` (recursive CTE; UNION stops on loops)."""
    walk=select(Task.id.label("node")).where(Task.id.in_(start)).cte("walk",recursive=True)
    walk=walk.union(select(target.label("node")).where(source==walk.c.node,target.is_not(None),*where))
    return db.scalar(select(walk.c.node).where(walk.c.node==goal).limit(1)) is not None


@router.put("/relations", responses=out.returns(out.RelationsOut))
def relations(pid:UUID,tid:UUID,body:Relations,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        t=task(db,pid,tid,subject,True,x_task_lease)
        people_only(db,pid,subject)
        existing=list(db.scalars(select(TaskDependency).where(TaskDependency.task_id==tid)))
        old = body.expected
        if old is not None and (old.parent_id != t.parent_id or old.blocker != t.blocker
                                or set(old.prerequisites) != {e.prerequisite_id for e in existing}):
            raise HTTPException(409, "Task changed")
        # PB-1203: check only the ids in the request, and walk the graph in the database.
        targets=set(body.prerequisites)
        wanted=targets|({body.parent_id} if body.parent_id is not None else set())
        if wanted and db.scalar(select(func.count(Task.id)).where(Task.id.in_(wanted),Task.project_id==pid))!=len(wanted):
            raise HTTPException(422,"Relations must stay within project")
        if body.parent_id is not None and reaches(db,Task.id,Task.parent_id,{body.parent_id},tid):
            raise HTTPException(409,"Parent cycle")
        if targets and reaches(db,TaskDependency.task_id,TaskDependency.prerequisite_id,targets,tid,TaskDependency.task_id!=tid):
            raise HTTPException(409,"Dependency cycle")
        t.parent_id=body.parent_id
        t.blocker=body.blocker
        for e in existing:
            if e.prerequisite_id not in targets: db.delete(e)
        for target in targets-{e.prerequisite_id for e in existing}:
            db.add(TaskDependency(task_id=tid,prerequisite_id=target))
        return {"parent_id":t.parent_id,"blocker":t.blocker,"prerequisites":list(targets)}
