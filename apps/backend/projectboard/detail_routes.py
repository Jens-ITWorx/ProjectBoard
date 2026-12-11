from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Header
from .lease_guard import enforce_lease
from pydantic import BaseModel, Field
from sqlalchemy import select
from .auth import identity
from .database import session_factory
from .core import get_project, READ, WRITE
from .core_models import Task
from .task_details import ChecklistItem, TaskDependency
from .graph import would_cycle

router=APIRouter(prefix="/api/v1/projects/{pid}/tasks/{tid}")

class Item(BaseModel):
    title:str=Field(min_length=1,max_length=300)
    done:bool=False

class ItemCompletion(BaseModel):
    done: bool

class Relations(BaseModel):
    parent_id:UUID|None=None
    blocker:str|None=Field(default=None,max_length=2000)
    prerequisites:list[UUID]=Field(default_factory=list,max_length=100)

def task(db,pid,tid,subject,write=False,token=None):
    p=get_project(db,pid,subject,WRITE if write else READ,write)
    if write and p.status=="archived":
        raise HTTPException(409,"Project archived")
    t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
    if t is None:
        raise HTTPException(404,"Task not found")
    if write: enforce_lease(db,p,tid,subject,token)
    return t

def item_data(i):
    return {"id":i.id,"title":i.title,"done":i.done}

@router.get("/details")
def details(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        t=task(db,pid,tid,subject)
        return {"parent_id":t.parent_id,"blocker":t.blocker,"prerequisites":list(db.scalars(select(TaskDependency.prerequisite_id).where(TaskDependency.task_id==tid))),"checklist":[item_data(i) for i in db.scalars(select(ChecklistItem).where(ChecklistItem.task_id==tid).order_by(ChecklistItem.id))]}

@router.post("/checklist",status_code=201)
def add_item(pid:UUID,tid:UUID,body:Item,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        task(db,pid,tid,subject,True,x_task_lease)
        i=ChecklistItem(task_id=tid,**body.model_dump())
        db.add(i)
        db.flush()
        return item_data(i)

@router.put("/checklist/{iid}")
def edit_item(pid:UUID,tid:UUID,iid:UUID,body:Item,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        task(db,pid,tid,subject,True,x_task_lease)
        i=db.scalar(select(ChecklistItem).where(ChecklistItem.id==iid,ChecklistItem.task_id==tid))
        if i is None: raise HTTPException(404,"Item not found")
        i.title=body.title
        i.done=body.done
        return item_data(i)


@router.patch("/checklist/{iid}")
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
        i=db.scalar(select(ChecklistItem).where(ChecklistItem.id==iid,ChecklistItem.task_id==tid))
        if i is None: raise HTTPException(404,"Item not found")
        db.delete(i)

@router.put("/relations")
def relations(pid:UUID,tid:UUID,body:Relations,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        t=task(db,pid,tid,subject,True,x_task_lease)
        tasks=list(db.scalars(select(Task).where(Task.project_id==pid)))
        ids={x.id for x in tasks}
        targets=set(body.prerequisites)
        if not targets<=ids or (body.parent_id is not None and body.parent_id not in ids):
            raise HTTPException(422,"Relations must stay within project")
        parents=[(x.id,x.parent_id) for x in tasks if x.parent_id is not None and x.id!=tid]
        if body.parent_id is not None and would_cycle(parents,tid,body.parent_id):
            raise HTTPException(409,"Parent cycle")
        edges=list(db.execute(select(TaskDependency.task_id,TaskDependency.prerequisite_id).where(TaskDependency.task_id.in_(ids),TaskDependency.task_id!=tid)))
        if any(would_cycle(edges,tid,target) for target in targets):
            raise HTTPException(409,"Dependency cycle")
        t.parent_id=body.parent_id
        t.blocker=body.blocker
        existing=list(db.scalars(select(TaskDependency).where(TaskDependency.task_id==tid)))
        for e in existing:
            if e.prerequisite_id not in targets: db.delete(e)
        for target in targets-{e.prerequisite_id for e in existing}:
            db.add(TaskDependency(task_id=tid,prerequisite_id=target))
        return {"parent_id":t.parent_id,"blocker":t.blocker,"prerequisites":list(targets)}
