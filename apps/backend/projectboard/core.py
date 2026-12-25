from datetime import date, datetime, timedelta, timezone
import os
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Header
from . import responses as out
from .lease_guard import enforce_lease
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .auth import identity
from .database import session_factory
from .workspaces import agent_of, require_membership, require_human, workspace_access
from .core_models import Project, Task
from .task_details import ChecklistItem, TaskDependency
from .agent_models import Agent, AgentEvent
from .responses import ProjectOut, TaskOut
from .worker_inputs import Priority, ProjectStatus, TaskCreate, TaskStatus

router = APIRouter(prefix="/api/v1")
READ = {"owner","admin","member","viewer"}
WRITE = {"owner","admin","member"}


def suggest_key(name:str,taken:set[str])->str:
    """PB-1414: a project key from its name, the same rule as the web form: initials of up to four words, or the
    first three letters of a single word; a number is added when the key is taken. "Website vernieuwen" -> "WV"."""
    import unicodedata
    plain=unicodedata.normalize("NFKD",name).encode("ascii","ignore").decode().upper()
    words=["".join(ch for ch in w if ch.isascii() and ch.isalnum()).lstrip("0123456789") for w in plain.split()]
    words=[w for w in words if w]
    base="".join(w[0] for w in words[:4]) if len(words)>1 else (words[0][:3] if words else "")
    if len(base)<2: base=(base+"PRJ")[:3]
    key,n=base[:12],2
    while key in taken:
        key=f"{base[:12-len(str(n))]}{n}"; n+=1
    return key

class ProjectCreate(BaseModel):
    # PB-1414: optional; without it the server suggests one from the name.
    key: str | None = Field(default=None,pattern=r"^[A-Z][A-Z0-9]{1,11}$")
    name: str = Field(min_length=1,max_length=200)
    description: str = Field(default="",max_length=20000)

class ProjectUpdate(BaseModel):
    name: str = Field(min_length=1,max_length=200)
    description: str = Field(max_length=20000)
    status: ProjectStatus

class NewTask(TaskCreate):
    """PB-1404: a task and its plan in one request, so quick add never leaves half a task behind."""
    assignee: str | None = Field(default=None,max_length=255)
    due_date: date | None = None
    # PB-1411: quick capture lands in the inbox; other clients keep the backlog default.
    status: Literal["inbox","backlog","ready","in_progress","verification"] = "backlog"

class TaskFields(BaseModel):
    """Only supplied fields participate in an update or a precondition."""
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=20000)
    priority: Priority | None = None
    status: TaskStatus | None = None


class TaskUpdate(TaskFields):
    expected: TaskFields | None = None

# What an agent may change through a full task update, even while it holds the lease. Finishing, cancelling and
# re-planning a task are decisions for people; an agent hands its work over for verification.
AGENT_FIELDS = {"title", "description", "priority", "status"}
AGENT_STATUSES = {"in_progress", "verification"}


class AgentStatusUpdate(BaseModel):
    status: Literal["in_progress", "verification"]

def project_data(p):
    return {"id":p.id,"workspace_id":p.workspace_id,"key":p.key,"name":p.name,"description":p.description,"status":p.status}

BOARD_GAP=1<<20  # space between board positions, so a move can take the midpoint (PB-1203)


def column_end(db,pid,status):
    """Next free position at the bottom of a board column, or None while the column has no placed cards yet."""
    from sqlalchemy import func
    last=db.scalar(select(func.max(Task.board_position)).where(Task.project_id==pid,Task.status==status))
    return None if last is None else last+BOARD_GAP


def historical_done():
    """Imported completion with unfulfilled mandatory verification, following evaluate_many."""
    from .verification_engine import missing_required
    return (Task.status == "done") & Task.import_key.is_not(None) & missing_required(Task.id)


def task_data(t,p):
    return {"id":t.id,"project_id":t.project_id,"key":f"{p.key}-{t.number:04d}","title":t.title,"description":t.description,"status":t.status,"priority":t.priority,"board_position":t.board_position}

def readiness(db,t):
    """Everything that stands between a task and `done`, in the order status_gates checks it."""
    from .verification_engine import evaluate
    keyed=lambda x:{"id":x.id,"key":f"{key}-{x.number:04d}","title":x.title,"status":x.status}
    key=db.scalar(select(Project.key).where(Project.id==t.project_id))
    prerequisites=[keyed(x) for x in db.scalars(select(Task).join(TaskDependency,TaskDependency.prerequisite_id==Task.id).where(TaskDependency.task_id==t.id,Task.status!="done").order_by(Task.number))]
    criteria=[c for c in evaluate(db,t.id)["criteria"] if c["required"] and not c["passed"]]
    checklist=len(list(db.scalars(select(ChecklistItem.id).where(ChecklistItem.task_id==t.id,ChecklistItem.done.is_(False)))))
    subtasks=[keyed(x) for x in db.scalars(select(Task).where(Task.parent_id==t.id,Task.status.not_in(["done","cancelled"])).order_by(Task.number))]
    from .execution_routes import latest_execution, pending_execution, task_work_type
    job = latest_execution(db, t.id)
    work_type = task_work_type(db, t.id)
    classification_waiting = bool(work_type and work_type.mode is None and work_type.requested_mode)
    execution_ready = job is None or (job.state == "validated" and job.reviewed_at is not None
                                      and job.review_decision != "changes_required")
    if work_type is not None and work_type.mode in {"implementation", "existing_patch"} and job is None:
        execution_ready = False
    if classification_waiting:
        execution_ready = False
    if execution_ready and job is not None and t.status == "verification":
        from .agent_routes import snapshot
        execution_ready = job.review_snapshot == snapshot(db, t)
    return {"blocker":t.blocker or None,"open_prerequisites":prerequisites,"unverified_criteria":len(criteria),"open_checklist":checklist,"open_subtasks":subtasks,
            "can_start":not t.blocker and not prerequisites and not classification_waiting and (job is None or not db.scalar(select(pending_execution(t.id)))),
            "can_finish":not t.blocker and not prerequisites and not criteria and not checklist and not subtasks and execution_ready}

def status_gates(db,t,status):
    """Prepare a status change in the caller's transaction, including re-verification."""
    validate_status(db, t, status)
    if t.status == "done" and status != "done":
        from .verification_engine import restart_verification
        restart_verification(db, t.id)

def validate_status(db, t, status):
    """Raise 409 when a task may not move to `status` (blockers, prerequisites, completion rules)."""
    from .verification_engine import status_error
    if status in {"verification", "done"}:
        from .execution_routes import latest_execution, task_work_type
        job = latest_execution(db, t.id)
        work_type = task_work_type(db, t.id)
        if work_type is not None and ((work_type.mode is None and work_type.requested_mode)
                                      or (work_type.mode in {"implementation", "existing_patch"} and job is None)):
            raise HTTPException(409, "Author work type and actual independent execution must be satisfied")
        if job is not None and (job.state != "validated" or job.reviewed_at is None):
            raise HTTPException(409, "Actual independent execution and review required")
        if status == "done" and job is not None:
            from .agent_routes import snapshot
            if (t.status != "verification" or job.review_decision == "changes_required"
                    or job.review_snapshot != snapshot(db, t)):
                raise HTTPException(409, "Current execution review must approve this context before completion")
    reason = status_error(db, t, status)
    if reason:
        raise HTTPException(409, reason)

def get_project(db,pid,subject,roles,lock=False):
    query=select(Project).where(Project.id==pid)
    if lock:
        query=query.with_for_update()
    p=db.scalar(query)
    if p is None:
        raise HTTPException(404,"Project not found")
    require_membership(db,p.workspace_id,subject,roles,project_id=p.id)
    return p

@router.get("/workspaces/{wid}/projects",response_model=list[ProjectOut])
def projects(wid:UUID,subject:str=Depends(identity),limit:int=100,offset:int=0):
    with session_factory()() as db:
        _, agent = workspace_access(db, wid, subject, READ)
        query = select(Project).where(Project.workspace_id == wid)
        if agent is not None and agent.project_ids is not None:
            query = query.where(Project.id.in_([UUID(value) for value in agent.project_ids]))
        query = query.order_by(Project.id).limit(max(1,min(limit,100))).offset(max(0,offset))
        return [project_data(project) for project in db.scalars(query)]

@router.post("/workspaces/{wid}/projects",status_code=201,response_model=ProjectOut)
def create_project(wid:UUID,body:ProjectCreate,subject:str=Depends(identity)):
    try:
        with session_factory()() as db,db.begin():
            require_membership(db,wid,subject,WRITE)
            require_human(db,wid,subject)
            data=body.model_dump()
            if not data["key"]:
                data["key"]=suggest_key(body.name,set(db.scalars(select(Project.key).where(Project.workspace_id==wid))))
            p=Project(workspace_id=wid,**data)
            db.add(p)
            db.flush()
            return project_data(p)
    except IntegrityError:
        raise HTTPException(409,f"Project key {body.key} is already in use in this workspace") from None

@router.put("/projects/{pid}",response_model=ProjectOut)
def update_project(pid:UUID,body:ProjectUpdate,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        for k,v in body.model_dump().items():
            setattr(p,k,v)
        return project_data(p)

@router.get("/projects/{pid}/tasks",response_model=list[TaskOut])
def tasks(pid:UUID,subject:str=Depends(identity),status:TaskStatus|None=None,limit:int=100,offset:int=0):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        query=select(Task).where(Task.project_id==pid)
        if status:
            query=query.where(Task.status==status)
        return [task_data(t,p) for t in db.scalars(query.order_by(Task.number).limit(max(1,min(limit,100))).offset(max(0,offset)))]

@router.post("/projects/{pid}/tasks",status_code=201,response_model=TaskOut)
def create_task(pid:UUID,body:NewTask,subject:str=Depends(identity)):
    return add_task(pid, body, subject)


@router.post("/projects/{pid}/tasks/inbox", status_code=201, response_model=TaskOut)
def capture_task(pid: UUID, body: TaskCreate, subject: str = Depends(identity)):
    # Agents with a claim grant may propose work; it lands in the inbox for a human to triage, so who does it
    # and by when is not theirs to set (TaskCreate, not NewTask).
    return add_task(pid, NewTask(**body.model_dump(), status="inbox"), subject, allow_agent=True)


def agent_proposal_limit():
    return max(1, int(os.getenv("PROJECTBOARD_AGENT_DAILY_TASKS") or 50))


def check_proposals(db, agent):
    """An agent may propose a bounded number of tasks per 24 hours, so a loop cannot flood somebody's inbox."""
    from sqlalchemy import func
    since = datetime.now(timezone.utc) - timedelta(days=1)
    # Lock the agent row: proposals in several projects at once count against the same budget.
    db.scalar(select(Agent.id).where(Agent.id == agent.id).with_for_update(key_share=True))
    proposed = db.scalar(select(func.count()).select_from(AgentEvent).where(
        AgentEvent.agent_id == agent.id, AgentEvent.action == "propose", AgentEvent.created_at > since))
    if proposed >= agent_proposal_limit():
        raise HTTPException(429, "Daily limit of proposed tasks reached; let a person triage the inbox first")


def add_task(pid: UUID, body: NewTask, subject: str, *, allow_agent: bool = False):
    from .planning_models import TaskPlan
    from .workspaces import access
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        agent=db.scalar(select(Agent).where(Agent.workspace_id==p.workspace_id,Agent.subject==subject))
        if agent is not None and (not allow_agent or agent.permission!="claim"):
            raise HTTPException(403,"Agent cannot perform administrative or unleased operations")
        if p.status=="archived":
            raise HTTPException(409,"Project archived")
        if agent is not None:
            check_proposals(db, agent)
        if body.assignee and access(db,p.workspace_id,body.assignee)[0] is None:
            raise HTTPException(422,"Assignee is not a member of this workspace")
        assignee=body.assignee
        if "assignee" not in body.model_fields_set:
            # PB-1411: in a workspace with one member, new work is theirs unless the request says otherwise.
            from .models import Membership
            members=list(db.scalars(select(Membership.subject).where(Membership.workspace_id==p.workspace_id).limit(2)))
            if len(members)==1: assignee=members[0]
        t=Task(project_id=pid,number=p.next_task_number,**body.model_dump(exclude={"assignee","due_date"}))
        p.next_task_number+=1
        db.add(t)
        db.flush()
        if agent is not None:
            db.add(AgentEvent(project_id=pid, agent_id=agent.id, task_id=t.id, action="propose", note="",
                              created_at=datetime.now(timezone.utc)))
        if assignee or body.due_date:
            db.add(TaskPlan(task_id=t.id,assignee=assignee or None,due_date=body.due_date))
        return task_data(t,p)

@router.get("/projects/{pid}/tasks/{tid}", response_model=TaskOut)
def get_task(pid: UUID, tid: UUID, subject: str = Depends(identity)):
    with session_factory()() as db:
        p = get_project(db, pid, subject, READ)
        t = db.scalar(select(Task).where(Task.id == tid, Task.project_id == pid))
        if t is None:
            raise HTTPException(404, "Task not found")
        result = task_data(t, p)
        if t.status == "done" and t.import_key is not None:
            result["historical_done"] = bool(db.scalar(select(historical_done()).where(Task.id == tid)))
        return result


@router.put("/projects/{pid}/tasks/{tid}",response_model=TaskOut)
def update_task(pid:UUID,tid:UUID,body:TaskUpdate,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        if p.status=="archived":
            raise HTTPException(409,"Project archived")
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid).with_for_update())
        if t is None:
            raise HTTPException(404,"Task not found")
        enforce_lease(db,p,tid,subject,x_task_lease)
        # PB-1601: legacy full updates remain supported. An editor sends only the
        # changed field and its original value, checked under the same row lock.
        changes = body.model_dump(exclude_unset=True, exclude={"expected"})
        if not changes or None in changes.values() or ("title" in changes and not changes["title"].strip()):
            raise HTTPException(422, "Invalid task update")
        if agent_of(db, p.workspace_id, subject) is not None and (
                not changes.keys() <= AGENT_FIELDS
                or changes.get("status", t.status) not in AGENT_STATUSES | {t.status}):
            raise HTTPException(403, "Agents move a task to in_progress or verification; a person decides the rest")
        if body.expected is not None:
            expected = body.expected.model_dump(exclude_unset=True)
            if not changes.keys() <= expected.keys():
                raise HTTPException(422, "Missing original value")
            if any(getattr(t, k) != v for k, v in expected.items()):
                raise HTTPException(409, "Task changed")
        moved = "status" in changes and t.status != body.status
        if moved:
            if body.status == "done" and any(k in changes and changes[k] != getattr(t, k) for k in ("title", "description", "priority")):
                from .execution_routes import latest_execution
                if latest_execution(db, t.id) is not None:
                    raise HTTPException(409, "Change instructions and review them before completing execution")
            status_gates(db,t,body.status)
            t.board_position=column_end(db,pid,body.status)
        for k,v in changes.items():
            setattr(t,k,v)
        if moved and t.status == "done":
            from .recurrence import on_completion
            on_completion(db, p, t)
        result = task_data(t,p)
        if t.status == "done" and t.import_key is not None:
            result["historical_done"] = bool(db.scalar(select(historical_done()).where(Task.id == tid)))
        return result


# Main's name for the status gates; kept for callers outside this module.
ensure_task_status = status_gates


@router.patch("/projects/{pid}/tasks/{tid}/agent-status",response_model=TaskOut)
def update_agent_status(pid: UUID, tid: UUID, body: AgentStatusUpdate, subject: str = Depends(identity), x_task_lease: UUID = Header()):
    with session_factory()() as db, db.begin():
        project = get_project(db, pid, subject, WRITE, lock=True)
        task = db.scalar(select(Task).where(Task.id == tid, Task.project_id == pid))
        if task is None:
            raise HTTPException(404, "Task not found")
        if project.status in {"paused","archived"} or task.status in {"done","cancelled"}:
            raise HTTPException(409, "Task unavailable")
        enforce_lease(db, project, tid, subject, str(x_task_lease), agent_required=True)
        status_gates(db, task, body.status)
        if task.status != body.status:
            task.status, task.board_position = body.status, column_end(db, pid, body.status)
            if task.status == "done":
                from .recurrence import on_completion
                on_completion(db, project, task)
        return task_data(task, project)

@router.get("/workspaces/{wid}/summary", responses=out.returns(out.SummaryOut))
def summary(wid:UUID,subject:str=Depends(identity)):
    from sqlalchemy import func
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        projects=db.scalar(select(func.count(Project.id)).where(Project.workspace_id==wid,Project.status!="archived"))
        rows=db.execute(select(Task.status,func.count(Task.id)).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,Project.status!="archived").group_by(Task.status)).all()
        blocked=db.scalar(select(func.count(Task.id)).join(Project,Project.id==Task.project_id).where(Project.workspace_id==wid,Project.status!="archived",Task.blocker.is_not(None),Task.status.not_in(["done","cancelled"])))
        return {"active_projects":projects,"tasks_by_status":dict(rows),"explicit_blockers":blocked}
