from datetime import datetime,timezone,timedelta
from uuid import UUID,uuid4
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,Field
from sqlalchemy import case, select
from sqlalchemy.orm import aliased
from .auth import identity
from .database import session_factory
from .core import get_project,READ,WRITE,project_data,task_data,ensure_task_status
from .core_models import Project, Task
from .agent_models import Agent,Lease,AgentEvent
from .workspaces import require_membership, require_human
from .models import Membership, Workspace
from .task_details import ChecklistItem, TaskDependency
from .verification_models import Criterion

router=APIRouter(prefix="/api/v1")
class Registration(BaseModel):
    subject:str=Field(min_length=1,max_length=255)
    permission:Literal["read","claim","disabled"]
    project_ids: list[UUID] | None = Field(default=None, max_length=100)
class LeaseRequest(BaseModel):
    token:UUID|None=None
    seconds:int=Field(default=300,ge=30,le=1800)
    note:str=Field(default="",max_length=10000)

@router.put("/workspaces/{wid}/agents")
def register(wid:UUID,body:Registration,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,{"owner","admin"})
        require_human(db,wid,subject)
        db.scalar(select(Workspace).where(Workspace.id==wid).with_for_update())
        if body.project_ids is not None:
            requested = set(body.project_ids)
            available = set(db.scalars(select(Project.id).where(Project.workspace_id==wid, Project.id.in_(requested))))
            if requested != available:
                raise HTTPException(422, "Agent project grants must stay within the workspace")
        a=db.scalar(select(Agent).where(Agent.workspace_id==wid,Agent.subject==body.subject))
        if a is None:
            a=Agent(workspace_id=wid,subject=body.subject,permission=body.permission)
            db.add(a)
        a.permission=body.permission
        if "project_ids" in body.model_fields_set:
            a.project_ids = None if body.project_ids is None else sorted(str(value) for value in body.project_ids)
        member = db.scalar(select(Membership).where(Membership.workspace_id==wid, Membership.subject==body.subject))
        role = "member" if body.permission=="claim" else "viewer"
        if member is None and body.project_ids and body.permission!="disabled":
            db.add(Membership(workspace_id=wid, subject=body.subject, role=role))
            a.managed_membership = True
        elif member is not None and a.managed_membership:
            member.role = role
        db.flush()
        return {"id":a.id,"permission":a.permission,"project_ids":a.project_ids}

def agent(db,p,subject,write=False):
    a=db.scalar(select(Agent).where(Agent.workspace_id==p.workspace_id,Agent.subject==subject))
    if a is None or a.permission not in ({"claim"} if write else {"read","claim"}):
        raise HTTPException(403,"Agent permission denied")
    return a

@router.get("/projects/{pid}/agent-context")
def context(pid:UUID,subject:str=Depends(identity),offset:int=0,limit:int=Query(100,ge=1,le=100),brief:bool=False):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        agent(db,p,subject)
        offset=max(0,offset)
        tasks=list(db.scalars(select(Task).where(Task.project_id==pid).order_by(Task.number).offset(offset).limit(limit+1)))
        rows=[task_data(task,p) for task in tasks[:limit]]
        if brief:
            rows=[{key:value for key,value in row.items() if key!="description"} for row in rows]
        return {"project":project_data(p),"tasks":rows,"limit":limit,"next_offset":offset+limit if len(tasks)>limit else None}


@router.get("/projects/{pid}/agent-ready-tasks")
def ready_tasks(pid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=50)):
    with session_factory()() as db:
        project = get_project(db, pid, subject, READ)
        agent(db, project, subject)
        if project.status in {"paused", "archived"}:
            return {"tasks": [], "next_offset": None}
        prerequisite = aliased(Task)
        pending = (select(TaskDependency.task_id).join(prerequisite, prerequisite.id == TaskDependency.prerequisite_id)
                   .where(TaskDependency.task_id == Task.id, prerequisite.status != "done").exists())
        leased = select(Lease.task_id).where(Lease.task_id == Task.id, Lease.expires_at > datetime.now(timezone.utc)).exists()
        priority = case({"critical": 0, "high": 1, "normal": 2, "low": 3}, value=Task.priority, else_=4)
        rows = list(db.scalars(select(Task)
                    .where(Task.project_id == pid, Task.status.in_(("ready", "backlog")), Task.blocker.is_(None), ~pending, ~leased)
                    .order_by(case((Task.status == "ready", 0), else_=1), priority, Task.number)
                    .offset(offset).limit(limit+1)))
        return {
            "tasks": [{key: value for key, value in task_data(task, project).items() if key != "description"} for task in rows[:limit]],
            "next_offset": offset+limit if len(rows)>limit else None,
        }


@router.get("/projects/{pid}/tasks/{tid}/agent-work-pack")
def work_pack(pid: UUID, tid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0)):
    limit = 25
    with session_factory()() as db:
        project = get_project(db, pid, subject, READ)
        agent(db, project, subject)
        task = db.scalar(select(Task).where(Task.project_id == pid, Task.id == tid))
        if task is None:
            raise HTTPException(404, "Task not found")
        checklist = list(db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == tid)
                                    .order_by(ChecklistItem.id).offset(offset).limit(limit+1)))
        prerequisites = list(db.scalars(select(Task).join(TaskDependency, Task.id == TaskDependency.prerequisite_id)
                                        .where(TaskDependency.task_id == tid, Task.project_id == pid)
                                        .order_by(Task.number).offset(offset).limit(limit+1)))
        criteria = list(db.scalars(select(Criterion).where(Criterion.task_id == tid, Criterion.active.is_(True))
                                  .order_by(Criterion.id).offset(offset).limit(limit+1)))
        task_values = task_data(task, project)
        task_values["description"] = task.description[:6000]
        from .issue_models import TaskIssueLink
        from .repository_models import Repository
        link = db.scalar(select(TaskIssueLink).where(TaskIssueLink.task_id == tid))
        repository = db.get(Repository, link.repository_id) if link is not None else None
        return {
            "task": task_values, "description_truncated": len(task.description)>6000,
            "blocker": task.blocker, "parent_id": task.parent_id,
            "issue": {"repository": repository.full_name, "number": link.issue_number, "state": link.state} if link is not None and repository is not None else None,
            "prerequisites": [{"id": item.id, "key": f"{project.key}-{item.number:04d}", "status": item.status} for item in prerequisites[:limit]],
            "checklist": [{"id": item.id, "title": item.title, "done": item.done} for item in checklist[:limit]],
            "criteria": [{"id": item.id, "description": item.description[:600], "description_truncated": len(item.description)>600,
                          "required": item.required} for item in criteria[:limit]],
            "next_offset": offset+limit if any(len(part)>limit for part in (checklist, prerequisites, criteria)) else None,
        }

@router.post("/projects/{pid}/tasks/{tid}/lease/{action}")
def lease(pid:UUID,tid:UUID,action:Literal["claim","heartbeat","handoff"],body:LeaseRequest,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        a=agent(db,p,subject,True)
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        if t is None: raise HTTPException(404,"Task not found")
        if p.status=="archived" or t.status in {"done","cancelled"}: raise HTTPException(409,"Task unavailable")
        now=datetime.now(timezone.utc)
        l=db.get(Lease,tid)
        expiry=l.expires_at if l else now
        if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
        active=l is not None and expiry>now
        if action=="claim":
            if p.status=="paused":
                raise HTTPException(409,"Project paused")
            ensure_task_status(db,t,"ready")
            if active: raise HTTPException(409,"Task already claimed")
            if l is None:
                l=Lease(task_id=tid,agent_id=a.id,token=uuid4(),expires_at=now)
                db.add(l)
            l.agent_id=a.id
            l.token=uuid4()
        elif not active or l.agent_id!=a.id or l.token!=body.token:
            raise HTTPException(409,"Lease invalid or expired")
        db.add(AgentEvent(project_id=pid,agent_id=a.id,task_id=tid,action=action,note=body.note,created_at=now))
        if action=="handoff":
            db.delete(l)
            return {"released":True}
        l.expires_at=now+timedelta(seconds=body.seconds)
        return {"token":l.token,"expires_at":l.expires_at}

@router.get("/projects/{pid}/agent-events")
def events(pid:UUID,subject:str=Depends(identity),offset:int=0):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        rows=db.scalars(select(AgentEvent).where(AgentEvent.project_id==pid).order_by(AgentEvent.created_at.desc(),AgentEvent.id).offset(max(0,offset)).limit(100))
        return [{"id":e.id,"agent_id":e.agent_id,"task_id":e.task_id,"action":e.action,"note":e.note,"created_at":e.created_at} for e in rows]

@router.get("/workspaces/{wid}/agents")
def agents(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,{"owner","admin"})
        require_human(db,wid,subject)
        return [{"id":a.id,"subject":a.subject,"permission":a.permission,"project_ids":a.project_ids} for a in db.scalars(select(Agent).where(Agent.workspace_id==wid).order_by(Agent.subject))]

@router.get("/projects/{pid}/agent-context/delta")
def delta(pid:UUID,subject:str=Depends(identity),cursor:UUID|None=None):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        agent(db,p,subject)
        query=select(AgentEvent).where(AgentEvent.project_id==pid)
        if cursor:
            previous=db.scalar(select(AgentEvent).where(AgentEvent.id==cursor,AgentEvent.project_id==pid))
            if previous is None: raise HTTPException(400,"Invalid cursor")
            from sqlalchemy import or_,and_
            query=query.where(or_(AgentEvent.created_at>previous.created_at,and_(AgentEvent.created_at==previous.created_at,AgentEvent.id>previous.id)))
        rows=list(db.scalars(query.order_by(AgentEvent.created_at,AgentEvent.id).limit(101)))
        more=len(rows)>100
        rows=rows[:100]
        return {"events":[{"id":e.id,"action":e.action,"task_id":e.task_id,"note":e.note,"created_at":e.created_at} for e in rows],"cursor":rows[-1].id if rows else cursor,"has_more":more}

@router.get("/projects/{pid}/context-changes")
def changes(pid:UUID,subject:str=Depends(identity),after:int=0,limit:int=Query(100,ge=1,le=100)):
    from .context_changes import ContextChange
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        agent(db,p,subject)
        rows=list(db.scalars(select(ContextChange).where(ContextChange.project_id==pid,ContextChange.seq>max(0,after)).order_by(ContextChange.seq).limit(limit+1)))
        more=len(rows)>limit
        rows=rows[:limit]
        return {"changes":[{"seq":r.seq,"entity":r.entity,"operation":r.operation,"record":r.record} for r in rows],"cursor":rows[-1].seq if rows else after,"has_more":more}
