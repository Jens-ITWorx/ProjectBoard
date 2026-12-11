from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Header
from .lease_guard import enforce_lease
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .auth import identity
from .database import session_factory
from .workspaces import require_membership, require_human, workspace_access
from .core_models import Project, Task
from .task_details import ChecklistItem, TaskDependency
from .agent_models import Agent

router = APIRouter(prefix="/api/v1")
READ = {"owner","admin","member","viewer"}
WRITE = {"owner","admin","member"}
ProjectStatus = Literal["idea","planned","active","paused","maintenance","archived"]
TaskStatus = Literal["inbox","backlog","ready","in_progress","verification","done","cancelled"]
Priority = Literal["critical","high","normal","low"]

class ProjectCreate(BaseModel):
    key: str = Field(pattern=r"^[A-Z][A-Z0-9]{1,11}$")
    name: str = Field(min_length=1,max_length=200)
    description: str = Field(default="",max_length=20000)

class ProjectUpdate(BaseModel):
    name: str = Field(min_length=1,max_length=200)
    description: str = Field(max_length=20000)
    status: ProjectStatus

class TaskCreate(BaseModel):
    title: str = Field(min_length=1,max_length=300)
    description: str = Field(default="",max_length=20000)
    priority: Priority = "normal"

class TaskUpdate(TaskCreate):
    status: TaskStatus

class AgentStatusUpdate(BaseModel):
    status: Literal["in_progress", "verification"]

def project_data(p):
    return {"id":p.id,"workspace_id":p.workspace_id,"key":p.key,"name":p.name,"description":p.description,"status":p.status}

def task_data(t,p):
    return {"id":t.id,"project_id":t.project_id,"key":f"{p.key}-{t.number:04d}","title":t.title,"description":t.description,"status":t.status,"priority":t.priority,"board_position":t.board_position}

def get_project(db,pid,subject,roles,lock=False):
    query=select(Project).where(Project.id==pid)
    if lock:
        query=query.with_for_update()
    p=db.scalar(query)
    if p is None:
        raise HTTPException(404,"Project not found")
    require_membership(db,p.workspace_id,subject,roles,project_id=p.id)
    return p

@router.get("/workspaces/{wid}/projects")
def projects(wid:UUID,subject:str=Depends(identity),limit:int=100,offset:int=0):
    with session_factory()() as db:
        _, agent = workspace_access(db, wid, subject, READ)
        query = select(Project).where(Project.workspace_id == wid)
        if agent is not None and agent.project_ids is not None:
            query = query.where(Project.id.in_([UUID(value) for value in agent.project_ids]))
        query = query.order_by(Project.id).limit(max(1,min(limit,100))).offset(max(0,offset))
        return [project_data(project) for project in db.scalars(query)]

@router.post("/workspaces/{wid}/projects",status_code=201)
def create_project(wid:UUID,body:ProjectCreate,subject:str=Depends(identity)):
    try:
        with session_factory()() as db,db.begin():
            require_membership(db,wid,subject,WRITE)
            require_human(db,wid,subject)
            p=Project(workspace_id=wid,**body.model_dump())
            db.add(p)
            db.flush()
            return project_data(p)
    except IntegrityError:
        raise HTTPException(409,"Project key already exists") from None

@router.put("/projects/{pid}")
def update_project(pid:UUID,body:ProjectUpdate,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        for k,v in body.model_dump().items():
            setattr(p,k,v)
        return project_data(p)

@router.get("/projects/{pid}/tasks")
def tasks(pid:UUID,subject:str=Depends(identity),status:TaskStatus|None=None,limit:int=100,offset:int=0):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        query=select(Task).where(Task.project_id==pid)
        if status:
            query=query.where(Task.status==status)
        return [task_data(t,p) for t in db.scalars(query.order_by(Task.number).limit(max(1,min(limit,100))).offset(max(0,offset)))]

@router.post("/projects/{pid}/tasks",status_code=201)
def create_task(pid:UUID,body:TaskCreate,subject:str=Depends(identity)):
    return add_task(pid, body, subject, "backlog")


@router.post("/projects/{pid}/tasks/inbox", status_code=201)
def capture_task(pid: UUID, body: TaskCreate, subject: str = Depends(identity)):
    # Agents with a claim grant may propose work; it lands in the inbox for a human to triage.
    return add_task(pid, body, subject, "inbox", allow_agent=True)


def add_task(pid: UUID, body: TaskCreate, subject: str, status: TaskStatus, *, allow_agent: bool = False):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        agent=db.scalar(select(Agent).where(Agent.workspace_id==p.workspace_id,Agent.subject==subject))
        if agent is not None and (not allow_agent or agent.permission!="claim"):
            raise HTTPException(403,"Agent cannot perform administrative or unleased operations")
        if p.status=="archived":
            raise HTTPException(409,"Project archived")
        t=Task(project_id=pid,number=p.next_task_number,status=status,**body.model_dump())
        p.next_task_number+=1
        db.add(t)
        db.flush()
        return task_data(t,p)

def ensure_task_status(db, task, status: TaskStatus):
    task_id = task.id
    if status in {"ready","in_progress","verification","done"}:
        if task.blocker:
            raise HTTPException(409,"Task has an unresolved blocker")
        pending=db.scalar(select(Task.id).join(TaskDependency,TaskDependency.prerequisite_id==Task.id).where(TaskDependency.task_id==task_id,Task.status!="done").limit(1))
        if pending is not None:
            raise HTTPException(409,"Prerequisites not completed")
    if status=="done":
        from .verification_engine import evaluate
        if not evaluate(db,task_id)["passed"]:
            raise HTTPException(409,"Required acceptance criteria not verified")
        if db.scalar(select(ChecklistItem.id).where(ChecklistItem.task_id==task_id,ChecklistItem.done.is_(False)).limit(1)) is not None:
            raise HTTPException(409,"Checklist incomplete")
        if db.scalar(select(Task.id).where(Task.parent_id==task_id,Task.status.not_in(["done","cancelled"])).limit(1)) is not None:
            raise HTTPException(409,"Subtasks incomplete")

@router.put("/projects/{pid}/tasks/{tid}")
def update_task(pid:UUID,tid:UUID,body:TaskUpdate,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        if p.status=="archived":
            raise HTTPException(409,"Project archived")
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        if t is None:
            raise HTTPException(404,"Task not found")
        enforce_lease(db,p,tid,subject,x_task_lease)
        ensure_task_status(db, t, body.status)
        if t.status!=body.status:t.board_position=None
        for k,v in body.model_dump().items():
            setattr(t,k,v)
        return task_data(t,p)


@router.patch("/projects/{pid}/tasks/{tid}/agent-status")
def update_agent_status(pid: UUID, tid: UUID, body: AgentStatusUpdate, subject: str = Depends(identity), x_task_lease: UUID = Header()):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, WRITE, lock=True)
        task = db.scalar(select(Task).where(Task.id == tid, Task.project_id == pid))
        if task is None:
            raise HTTPException(404, "Task not found")
        if project.status in {"paused","archived"} or task.status in {"done","cancelled"}:
            raise HTTPException(409, "Task unavailable")
        enforce_lease(db, project, tid, subject, str(x_task_lease), agent_required=True)
        ensure_task_status(db, task, body.status)
        if task.status != body.status:
            task.status, task.board_position = body.status, None
        return task_data(task, project)

@router.get("/workspaces/{wid}/summary")
def summary(wid:UUID,subject:str=Depends(identity)):
    from sqlalchemy import func
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        projects=db.scalar(select(func.count(Project.id)).where(Project.workspace_id==wid,Project.status!="archived"))
        rows=db.execute(select(Task.status,func.count(Task.id)).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,Project.status!="archived").group_by(Task.status)).all()
        blocked=db.scalar(select(func.count(Task.id)).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,Project.status!="archived",Task.blocker.is_not(None),Task.status.not_in(["done","cancelled"])))
        return {"active_projects":projects,"tasks_by_status":dict(rows),"explicit_blockers":blocked}
