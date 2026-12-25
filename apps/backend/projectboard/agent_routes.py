from datetime import datetime,timezone,timedelta
from uuid import UUID,uuid4
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel,Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import aliased
from . import responses as out
from .auth import execution_worker, hermes, identity, is_delegated
from .planning_models import TaskPlan
from .workspaces import access
from .core import column_end
from pydantic import StrictBool, ConfigDict
from hashlib import sha256
import json
from .database import session_factory
from .core import get_project,READ,WRITE,project_data,task_data,ensure_task_status
from .core_models import Project, Task
from .agent_models import Agent,Lease,AgentEvent
from .workspaces import agent_of, require_membership, require_human, workspace_access
from .models import Membership, Workspace
from .task_details import ChecklistItem, TaskDependency
from .verification_models import Criterion
from .repository_models import Repository, ProjectRepository
from .execution_models import HermesExecution, TaskWorkType
from .execution_contract import typed_handoff_required
from .execution_lanes import COMPLEX_PRIORITIES, lane_of, pause_reason, paused_lanes, require_running

router=APIRouter(prefix="/api/v1")
class Registration(BaseModel):
    subject:str=Field(min_length=1,max_length=255)
    permission:Literal["read","claim","disabled"]
    # PB-1302: optional readable name; omitted keeps the current one, an empty string clears it.
    name:str|None=Field(default=None,max_length=100)
    project_ids: list[UUID] | None = Field(default=None, max_length=100)
    # PB-2002: omitted keeps the current mode; new agents take every unassigned task.
    task_mode: Literal["all", "labeled"] | None = None

MANAGERS={"owner","admin"}


def release_leases(db,agent,note,keep=None):
    """End an agent's leases, except in the projects of `keep`. The card is free at once instead of when the lease
    lapses; "changed" records that the work was stopped from outside and not that an attempt failed."""
    now=datetime.now(timezone.utc)
    for lease,project_id in db.execute(select(Lease,Task.project_id).join(Task,Task.id==Lease.task_id).where(Lease.agent_id==agent.id)).all():
        if keep is not None and str(project_id) in keep: continue
        db.add(AgentEvent(project_id=project_id,agent_id=agent.id,task_id=lease.task_id,action="changed",note=note,created_at=now))
        db.delete(lease)


class LeaseRequest(BaseModel):
    token:UUID|None=None
    seconds:int=Field(default=300,ge=30,le=1800)
    note:str=Field(default="",max_length=10000)

@router.put("/workspaces/{wid}/agents", responses=out.returns(out.AgentOut))
def register(wid:UUID,body:Registration,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,{"owner","admin"})
        require_human(db,wid,subject)
        db.scalar(select(Workspace).where(Workspace.id==wid).with_for_update())
        if (hermes(body.subject) or execution_worker(body.subject)) and body.permission != "disabled" and not body.project_ids:
            raise HTTPException(422, "Explicit Hermes project grants required" if hermes(body.subject) else "Explicit executor project grants required")
        if body.project_ids is not None:
            requested = set(body.project_ids)
            available = set(db.scalars(select(Project.id).where(Project.workspace_id==wid, Project.id.in_(requested))))
            if requested != available:
                raise HTTPException(422, "Agent project grants must stay within the workspace")
        a=db.scalar(select(Agent).where(Agent.workspace_id==wid,Agent.subject==body.subject))
        member=db.scalar(select(Membership).where(Membership.workspace_id==wid,Membership.subject==body.subject))
        if a is None and member is not None and member.role in MANAGERS and not is_delegated(body.subject):
            # An agent registration takes away a person's own rights. For someone who runs the workspace that would be a
            # way around the rules for changing roles, including the rule that a workspace keeps an owner.
            raise HTTPException(409,"Owners and admins are people. Change the role first to use this subject as an agent")
        if a is None:
            a=Agent(workspace_id=wid,subject=body.subject,permission=body.permission)
            db.add(a)
        else:
            # Ending a lease writes to its project's journal. Take those projects first, in the order a claim or heartbeat
            # takes them (project, then agent), or PostgreSQL has to break a deadlock and the access may stay.
            held=select(Task.project_id).join(Lease,Lease.task_id==Task.id).where(Lease.agent_id==a.id)
            db.scalars(select(Project.id).where(Project.id.in_(held)).order_by(Project.id).with_for_update()).all()
        a.permission=body.permission
        if body.name is not None: a.name=body.name.strip() or None
        if body.task_mode is not None: a.task_mode=body.task_mode
        if "project_ids" in body.model_fields_set:
            a.project_ids = None if body.project_ids is None else sorted(str(value) for value in body.project_ids)
        db.flush()
        if a.permission!="claim": release_leases(db,a,"Agent access withdrawn")
        elif a.project_ids is not None: release_leases(db,a,"Project grant withdrawn",keep=set(a.project_ids))
        role = "member" if body.permission=="claim" else "viewer"
        if member is None and body.project_ids and body.permission!="disabled":
            db.add(Membership(workspace_id=wid, subject=body.subject, role=role))
            a.managed_membership = True
        elif member is not None and a.managed_membership:
            member.role = role
        db.flush()
        return agent_data(a)

@router.delete("/workspaces/{wid}/agents/{agent_id}",status_code=204)
def unregister(wid:UUID,agent_id:UUID,subject:str=Depends(identity)):
    """Undo a registration, so a subject that was registered by mistake gets its own rights back. An agent that has
    worked here stays in the audit trail and can only be disabled."""
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,MANAGERS)
        require_human(db,wid,subject)
        db.scalar(select(Workspace).where(Workspace.id==wid).with_for_update())
        a=db.scalar(select(Agent).where(Agent.workspace_id==wid,Agent.id==agent_id))
        if a is None: raise HTTPException(404,"Agent not found")
        worked=select(AgentEvent.id).where(AgentEvent.agent_id==a.id).exists()|select(HermesExecution.id).where(
            (HermesExecution.requester_id==a.id)|(HermesExecution.executor_id==a.id)|(HermesExecution.reviewer_id==a.id)).exists()
        if db.scalar(select(worked)): raise HTTPException(409,"This agent has worked on tasks; disable it instead")
        for lease in db.scalars(select(Lease).where(Lease.agent_id==a.id)): db.delete(lease)
        if a.managed_membership:
            member=db.scalar(select(Membership).where(Membership.workspace_id==wid,Membership.subject==a.subject))
            if member is not None: db.delete(member)
        db.flush()
        db.delete(a)

def agent_data(a):
    return {"id":a.id,"subject":a.subject,"name":a.name,"permission":a.permission,"project_ids":a.project_ids,"task_mode":a.task_mode or "all"}

def agent(db,p,subject,write=False):
    a=agent_of(db,p.workspace_id,subject)
    if a is None or a.permission not in ({"claim"} if write else {"read","claim"}):
        raise HTTPException(403,"Agent permission denied")
    return a

@router.get("/projects/{pid}/agent-context", responses=out.returns(out.AgentContext))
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


class LabelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class LabelState(LabelInput):
    assignee: str | None
    can_edit: bool
    assigned_to_hermes: bool
    # None while no Hermes worker may claim in this project; the label only matters in labeled mode.
    hermes_mode: Literal["all", "labeled"] | None


def hermes_mode(db, project):
    workers = db.scalars(select(Agent).where(Agent.workspace_id == project.workspace_id, Agent.subject.like("hermes:%"),
                                             Agent.permission == "claim"))
    modes = {worker.task_mode or "all" for worker in workers if str(project.id) in (worker.project_ids or [])}
    return "all" if "all" in modes else "labeled" if modes else None


def task_label(db, pid, tid, subject, body=None):
    project = get_project(db, pid, subject, WRITE if body else READ, lock=body is not None)
    member, worker = access(db, project.workspace_id, subject)
    editable = member.role in WRITE and worker is None and project.status != "archived"
    task = db.scalar(select(Task).where(Task.project_id == pid, Task.id == tid))
    if task is None:
        raise HTTPException(404, "Task not found")
    if body is not None:
        if not editable:
            raise HTTPException(403, "Only human project editors can change this label")
        task.hermes_auto = body.enabled
    owner = db.scalar(select(TaskPlan.assignee).where(TaskPlan.task_id == tid))
    return LabelState(enabled=task.hermes_auto, assignee=owner, can_edit=editable,
                      assigned_to_hermes=hermes(owner or ""), hermes_mode=hermes_mode(db, project))


@router.get("/projects/{pid}/tasks/{tid}/hermes-auto")
def read_label(pid: UUID, tid: UUID, subject: str = Depends(identity)) -> LabelState:
    with session_factory()() as db:
        return task_label(db, pid, tid, subject)


@router.put("/projects/{pid}/tasks/{tid}/hermes-auto")
def set_label(pid: UUID, tid: UUID, body: LabelInput, subject: str = Depends(identity)) -> LabelState:
    with session_factory()() as db, db.begin():
        return task_label(db, pid, tid, subject, body)


def eligible(subject, mode):
    """Hermes takes queued work assigned to it, unassigned work (all of it, or only labelled cards), and
    resumes its own In progress cards once their lease has lapsed. Work assigned to anyone else stays theirs."""
    assignment = select(TaskPlan.assignee).where(TaskPlan.task_id == Task.id).scalar_subquery()
    free = assignment.is_(None) if mode == "all" else assignment.is_(None) & Task.hermes_auto.is_(True)
    queued = Task.status.in_(("ready", "backlog")) & ((assignment == subject) | free)
    return queued | ((Task.status == "in_progress") & (assignment == subject))


def guard(db, project, task, subject, mode):
    if (project.status in {"paused", "archived"}
            or not db.scalar(select(Task.id).where(Task.id == task.id, eligible(subject, mode)))):
        raise HTTPException(409, "Task unavailable")
    ensure_task_status(db, task, "ready")


def start_work(db, project, task, subject):
    """A Hermes claim shows on the board: the card moves to In progress and is assigned to Hermes if nobody had it."""
    ensure_task_status(db, task, "in_progress")
    plan = db.get(TaskPlan, task.id)
    if plan is None:
        db.add(TaskPlan(task_id=task.id, assignee=subject))
    elif plan.assignee is None:
        plan.assignee = subject
    if task.status != "in_progress":
        task.status, task.board_position = "in_progress", column_end(db, project.id, "in_progress")
    db.flush()


def _snapshot_values(db, task):
    """PB-2003: the instructions Hermes works from: title, description, column, parent, checklist wording, active
    acceptance criteria and prerequisites. Progress is left out (checklist ticks, evidence, comments, plan), so
    Hermes' own writes and a reviewer's remark do not void the claim; heartbeat reports new comments instead."""
    values = [task.title, task.description, task.status, task.parent_id,
              sorted(db.scalars(select(ChecklistItem.title).where(ChecklistItem.task_id == task.id))),
              sorted([c.description, c.required] for c in db.scalars(
                  select(Criterion).where(Criterion.task_id == task.id, Criterion.active.is_(True)))),
              sorted(str(v) for v in db.scalars(
                  select(TaskDependency.prerequisite_id).where(TaskDependency.task_id == task.id)))]
    return values


def _snapshot_hash(values):
    return sha256(json.dumps(values, default=str).encode()).hexdigest()


def _snapshot_scope_values(db, task):
    """Project instructions and linked repository identities are part of the worker's context.
    Sync cursors and activity metadata are deliberately excluded: they are not instructions."""
    project = db.get(Project, task.project_id)
    repositories = db.scalars(select(Repository).join(ProjectRepository, ProjectRepository.repository_id == Repository.id)
                              .where(ProjectRepository.project_id == task.project_id))
    scope = {"project": [project.key, project.name, project.description or ""],
             "repositories": sorted([str(r.id), r.provider, r.instance, r.external_id, r.full_name, r.default_branch]
                                    for r in repositories)}
    work_type = db.get(TaskWorkType, task.id)
    if work_type is not None and work_type.mode is not None:
        scope["work_type"] = work_type.mode
    return scope


def snapshot(db, task):
    # Priority determines the lane; repository and project context determine what the worker is reviewing.
    return _snapshot_hash(_snapshot_values(db, task) + [{"priority": task.priority}, _snapshot_scope_values(db, task)])


def snapshot_matches(db, task, claimed):
    values = _snapshot_values(db, task)
    priority = [{"priority": task.priority}]
    # Keep both pre-scope hash formats valid until those leases end; new claims include the complete scope.
    if claimed in (_snapshot_hash(values), _snapshot_hash(values + priority)):
        return True
    return claimed == _snapshot_hash(values + priority + [_snapshot_scope_values(db, task)])



# PB-2003: claims without a result before Hermes stops and asks a person to look at the card.
MAX_ATTEMPTS = 3
RANK = {"in_progress": 0, "ready": 1}
PRIORITY_RANK = {"critical": 0, "high": 1, "normal": 2, "low": 3}


def attempts(db, task_id, agent_id):
    """Fruitless claims since this worker last handed the task off, blocked it, or was stopped by a change to it or a
    paused lane. PB-2102: asking for an execution is not a result. A claim that led to one is excused only while that
    execution runs or its candidate awaits this worker's review, or when others ended it (changed context, withdrawn).
    Failed executions and candidates replaced by yet another request count, or the card would go round forever."""
    reset = db.scalar(select(func.max(AgentEvent.created_at)).where(
        AgentEvent.task_id == task_id, AgentEvent.agent_id == agent_id,
        AgentEvent.action.in_(("handoff", "block", "changed", "paused", "classification_requested"))))
    claims = select(func.count()).select_from(AgentEvent).where(
        AgentEvent.task_id == task_id, AgentEvent.agent_id == agent_id, AgentEvent.action == "claim")
    jobs = select(HermesExecution.state).where(HermesExecution.task_id == task_id, HermesExecution.requester_id == agent_id)
    if reset is not None:
        claims = claims.where(AgentEvent.created_at > reset)
        jobs = jobs.where(HermesExecution.created_at > reset)
    states = list(db.scalars(jobs.order_by(HermesExecution.created_at, HermesExecution.id)))
    excused = sum(state in {"queued", "running", "stale", "withdrawn"} for state in states) + (states[-1:] == ["validated"])
    return max(0, db.scalar(claims) - excused)


def park(db, project, task, subject, reason, now):
    """Hermes stops with a question: the card goes back to Ready, still assigned to Hermes, blocked by the question.
    A person answers in a comment and clears the blocker; the card then returns to Hermes' queue."""
    from .issue_models import TaskComment
    db.add(TaskComment(task_id=task.id, author=subject, author_kind="agent", body=reason, created_at=now, issue_state=None))
    task.status, task.board_position = "ready", column_end(db, project.id, "ready")
    task.blocker = reason[:2000]


def comments_since_claim(db, task_id, agent_id, subject):
    claimed = (select(func.max(AgentEvent.created_at))
               .where(AgentEvent.task_id == task_id, AgentEvent.agent_id == agent_id, AgentEvent.action == "claim")
               .scalar_subquery())
    from .issue_models import TaskComment
    return db.scalar(select(func.count()).select_from(TaskComment).where(
        TaskComment.task_id == task_id, TaskComment.created_at > claimed,
        TaskComment.author.is_(None) | (TaskComment.author != subject)))


def queue_conditions(subject, worker):
    """Shared eligibility for project and workspace queues, including resumable but not actively leased work."""
    prerequisite = aliased(Task)
    pending = (select(TaskDependency.task_id).join(prerequisite, prerequisite.id == TaskDependency.prerequisite_id)
               .where(TaskDependency.task_id == Task.id, prerequisite.status != "done").exists())
    leased = select(Lease.task_id).where(Lease.task_id == Task.id, Lease.expires_at > datetime.now(timezone.utc)).exists()
    scope = eligible(subject, worker.task_mode) if hermes(subject) else Task.status.in_(("ready", "backlog"))
    from .execution_routes import classification_pending, pending_execution
    return Task.blocker.is_(None), ~pending, ~leased, ~pending_execution(Task.id), ~classification_pending(Task.id), scope


def in_lane(lane):
    complex_priority = Task.priority.in_(COMPLEX_PRIORITIES)
    return complex_priority if lane == "complex" else ~complex_priority


def stopped_lanes(db, workspace_id, subject):
    """PB-2102: lanes the dashboard paused; their cards are not offered to Hermes, because a claim would be refused."""
    return paused_lanes(db, workspace_id) if hermes(subject) else []


def queue(db, project, subject, worker):
    """Unblocked, unleased work in board order: Hermes' own In progress cards first, then Ready and Backlog top-down."""
    rank = case(RANK, value=Task.status, else_=2)
    return (select(Task).where(Task.project_id == project.id, *queue_conditions(subject, worker),
                               *(~in_lane(lane) for lane in stopped_lanes(db, project.workspace_id, subject)))
            .order_by(rank, Task.board_position.is_(None), Task.board_position, Task.number))


@router.get("/projects/{pid}/agent-ready-tasks", responses=out.returns(out.ReadyTasks))
def ready_tasks(pid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=50)):
    with session_factory()() as db:
        project = get_project(db, pid, subject, READ)
        worker = agent(db, project, subject)
        if project.status in {"paused", "archived"}:
            return {"tasks": [], "next_offset": None}
        rows = list(db.scalars(queue(db, project, subject, worker).offset(offset).limit(limit+1)))
        return {
            "tasks": [{key: value for key, value in task_data(task, project).items() if key != "description"} for task in rows[:limit]],
            "next_offset": offset+limit if len(rows)>limit else None,
        }


@router.get("/workspaces/{wid}/agent-queue", responses=out.returns(out.AgentQueue))
def agent_queue(wid: UUID, subject: str = Depends(identity), limit: int = Query(10, ge=1, le=50),
                lane: Literal["standard", "complex"] | None = None, require_criteria: bool = False):
    """PB-2003: the next work across every project granted to this agent, so a worker needs one call per round.
    Own In progress cards first, then Ready, then Backlog; within a rank by priority, then project and board order.
    An optional lane filters low/normal or high/critical before the limit; counts cover all eligible lane rows.
    PB-2102: `open_reviews` counts this worker's results that still wait for a person, and `has_criteria` tells whether
    a card says when it is done, so a caller can hold back new work. `require_criteria` leaves out new cards without."""
    with session_factory()() as db:
        _, worker = workspace_access(db, wid, subject, {"owner", "admin", "member", "viewer"})
        if worker is None or worker.permission not in {"read", "claim"}:
            raise HTTPException(403, "Agent permission denied")
        candidates = (select(Task, Project).join(Project, Project.id == Task.project_id)
                      .where(Project.workspace_id == wid, Project.status.not_in(("paused", "archived")),
                             *queue_conditions(subject, worker)))
        granted = [] if worker.project_ids is None else [Project.id.in_([UUID(value) for value in worker.project_ids])]
        candidates = candidates.where(*granted)
        open_reviews = db.scalar(select(func.count()).select_from(Task).join(Project, Project.id == Task.project_id)
                                 .join(TaskPlan, TaskPlan.task_id == Task.id)
                                 .where(Project.workspace_id == wid, Project.status != "archived", *granted,
                                        Task.status == "verification", TaskPlan.assignee == subject))
        # Aggregate the full eligible queue independently of the lane and its returned page, not a capped sample.
        counts = {"standard": 0, "complex": 0, "in_progress": 0}
        grouped = candidates.with_only_columns(Task.priority, Task.status, func.count()).group_by(Task.priority, Task.status)
        for priority, status, count in db.execute(grouped):
            counts["complex" if priority in COMPLEX_PRIORITIES else "standard"] += count
            if status == "in_progress":
                counts["in_progress"] += count
        if lane is not None:
            candidates = candidates.where(in_lane(lane))
        stopped = stopped_lanes(db, wid, subject)
        candidates = candidates.where(*(~in_lane(name) for name in stopped))
        has_criteria = select(Criterion.id).where(Criterion.task_id == Task.id, Criterion.active.is_(True)).exists()
        if require_criteria:
            candidates = candidates.where(has_criteria | (Task.status == "in_progress"))
        # Sort the whole candidate set in SQL before applying any cap, including within a single large project.
        ordered = candidates.add_columns(has_criteria).order_by(case(RANK, value=Task.status, else_=2),
                                      case(PRIORITY_RANK, value=Task.priority, else_=2), Project.key,
                                      Task.board_position.is_(None), Task.board_position, Task.number).limit(limit)
        return {"tasks": [{"project": {"id": project.id, "key": project.key, "name": project.name},
                           **{key: value for key, value in task_data(task, project).items() if key != "description"},
                           "has_criteria": bool(described)}
                          for task, project, described in db.execute(ordered)],
                "counts": counts, "open_reviews": open_reviews, "paused_lanes": stopped}


def description_page(text: str, offset: int, page_size: int, chunk_size: int):
    """Bound each text page independently of the collection row count.
    The digest detects a changed description between work-pack requests."""
    start = min((offset // page_size) * chunk_size, len(text))
    end = min(start + chunk_size, len(text))
    return {"start": start, "end": end, "total_chars": len(text),
            "sha256": sha256(text.encode("utf-8")).hexdigest(), "content": text[start:end]}


@router.get("/projects/{pid}/tasks/{tid}/agent-work-pack", responses=out.returns(out.WorkPack))
def work_pack(pid: UUID, tid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0)):
    limit = 25
    with session_factory()() as db:
        project = get_project(db, pid, subject, READ)
        worker = agent(db, project, subject)
        task = db.scalar(select(Task).where(Task.project_id == pid, Task.id == tid))
        if task is None:
            raise HTTPException(404, "Task not found")
        if hermes(subject):
            guard(db, project, task, subject, worker.task_mode)
        checklist = list(db.scalars(select(ChecklistItem).where(ChecklistItem.task_id == tid)
                                    .order_by(*ChecklistItem.in_order()).offset(offset).limit(limit+1)))
        prerequisites = list(db.scalars(select(Task).join(TaskDependency, Task.id == TaskDependency.prerequisite_id)
                                        .where(TaskDependency.task_id == tid, Task.project_id == pid)
                                        .order_by(Task.number).offset(offset).limit(limit+1)))
        criteria = list(db.scalars(select(Criterion).where(Criterion.task_id == tid, Criterion.active.is_(True))
                                  .order_by(*Criterion.in_order()).offset(offset).limit(limit+1)))
        task_values = task_data(task, project)
        task_values["description"] = task.description[:6000]
        task_text = description_page(task.description, offset, limit, 6000)
        project_text = description_page(project.description or "", offset, limit, 6000)
        from .issue_models import TaskIssueLink, TaskComment
        from .repository_models import Repository, ProjectRepository
        from .verification_engine import evaluate
        from .execution_routes import latest_execution, public_job, work_type_data
        link = db.scalar(select(TaskIssueLink).where(TaskIssueLink.task_id == tid))
        repository = db.get(Repository, link.repository_id) if link is not None else None
        # PB-2003: everything a worker needs to finish the card without asking: where the code lives, what people
        # said (questions answered, reasons a review was rejected, earlier results), and the card's surroundings.
        repositories = list(db.scalars(select(Repository).join(ProjectRepository, ProjectRepository.repository_id == Repository.id)
                                       .where(ProjectRepository.project_id == pid).order_by(Repository.full_name, Repository.id)
                                       .offset(offset).limit(limit+1)))
        comments = list(db.scalars(select(TaskComment).where(TaskComment.task_id == tid)
                                   .order_by(TaskComment.created_at.desc(), TaskComment.id.desc()).limit(limit)))[::-1]
        parent = db.get(Task, task.parent_id) if task.parent_id else None
        subtasks = list(db.scalars(select(Task).where(Task.parent_id == tid, Task.project_id == pid)
                                   .order_by(Task.number).offset(offset).limit(limit+1)))
        reviewed = {item["id"]: item for item in evaluate(db, tid)["criteria"]}

        def review_state(item):
            state = reviewed.get(item.id) or {"passed": False, "evidence": []}
            latest = next((review for evidence in reversed(state["evidence"]) for review in evidence["reviews"][:1]), None)
            return {"passed": state["passed"],
                    "last_review": {"decision": latest["decision"], "note": latest["note"][:2000]} if latest else None}

        return {
            "task": task_values, "description_truncated": len(task.description)>6000,
            "description_pages": {"task": task_text, "project": project_text},
            "blocker": task.blocker, "parent_id": task.parent_id,
            "execution": public_job(latest_execution(db, tid)), **work_type_data(db, tid),
            "project": {"key": project.key, "name": project.name, "description": (project.description or "")[:2000],
                        "description_truncated": len(project.description or "") > 2000},
            "parent": {"id": parent.id, "key": f"{project.key}-{parent.number:04d}", "title": parent.title, "status": parent.status} if parent else None,
            "subtasks": [{"id": item.id, "key": f"{project.key}-{item.number:04d}", "title": item.title, "status": item.status} for item in subtasks[:limit]],
            "repositories": [{"full_name": item.full_name, "provider": item.provider, "instance": item.instance,
                              "default_branch": item.default_branch} for item in repositories[:limit]],
            "issue": {"repository": repository.full_name, "number": link.issue_number, "state": link.state} if link is not None and repository is not None else None,
            "comments": [{"author": item.author or f"gitea:{item.author_name or 'gitea'}", "kind": item.author_kind,
                          "own": item.author == subject, "created_at": item.created_at, "body": item.body[:4000],
                          "body_truncated": len(item.body) > 4000} for item in comments],
            "prerequisites": [{"id": item.id, "key": f"{project.key}-{item.number:04d}", "status": item.status} for item in prerequisites[:limit]],
            "checklist": [{"id": item.id, "title": item.title, "done": item.done} for item in checklist[:limit]],
            "criteria": [{"id": item.id, "description": item.description[:600], "description_truncated": len(item.description)>600,
                          "required": item.required, **review_state(item)} for item in criteria[:limit]],
            "next_offset": offset+limit if (
                any(len(part)>limit for part in (checklist, prerequisites, criteria, subtasks, repositories))
                or any(page["end"] < page["total_chars"] for page in (task_text, project_text))
            ) else None,
        }

@router.post("/projects/{pid}/tasks/{tid}/lease/{action}", responses=out.returns(out.LeaseOut | out.LeaseReleased))
def lease(pid:UUID,tid:UUID,action:Literal["claim","heartbeat","handoff","block"],body:LeaseRequest,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        a=agent(db,p,subject,True)
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        if t is None: raise HTTPException(404,"Task not found")
        if p.status=="archived" or t.status in {"done","cancelled"}: raise HTTPException(409,"Task unavailable")
        if action=="block" and not hermes(subject):
            raise HTTPException(403,"Only Hermes workers block their own work")
        if hermes(subject):
            # Serialize revocation with claim, heartbeat and delivery.
            db.refresh(a, with_for_update=True)
            if a.permission != "claim" or str(pid) not in (a.project_ids or []):
                raise HTTPException(403, "Project grant revoked")
            guard(db, p, t, subject, a.task_mode)
        now=datetime.now(timezone.utc)
        l=db.get(Lease,tid)
        expiry=l.expires_at if l else now
        if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
        active=l is not None and expiry>now
        if action=="claim":
            work_type = db.get(TaskWorkType, tid)
            if work_type is not None and work_type.mode is None and work_type.requested_mode:
                raise HTTPException(409, "Task is awaiting author work-type classification")
            from .execution_routes import expire_pending, pending_execution
            expire_pending(db, tid)
            if db.scalar(select(pending_execution(tid))):
                raise HTTPException(409, "Task is awaiting its independent executor")
            if p.status=="paused":
                raise HTTPException(409,"Project paused")
            if hermes(subject):
                require_running(db, p.workspace_id, lane_of(t.priority))
            ensure_task_status(db,t,"ready")
            if active:
                # The MCP bridge supplies a random claim token before sending the request.
                # A lost response can then be replayed without extending the lease or counting a second attempt.
                if body.token is None or l.agent_id != a.id or l.token != body.token:
                    raise HTTPException(409,"Task already claimed")
                if hermes(subject) and not snapshot_matches(db, t, l.claim_snapshot):
                    db.delete(l)
                    db.add(AgentEvent(project_id=pid,agent_id=a.id,task_id=tid,action="changed",note="",created_at=now))
                    return JSONResponse(status_code=409, content={"detail": "Task changed since claim"})
                return {"token":l.token,"expires_at":expiry}
            if l is not None and body.token is not None and l.token == body.token:
                raise HTTPException(409,"Claim receipt expired; start a new claim")
            if hermes(subject) and attempts(db, tid, a.id) >= MAX_ATTEMPTS:
                # PB-2003: a card Hermes keeps failing would otherwise come back first forever and starve the board.
                reason = (f"Hermes stopped after {MAX_ATTEMPTS} attempts without a result. Check the task, answer in a "
                          "comment if something is unclear, then clear this blocker to let Hermes try again.")
                park(db, p, t, subject, reason, now)
                db.add(AgentEvent(project_id=pid,agent_id=a.id,task_id=tid,action="block",note=reason,created_at=now))
                if l is not None: db.delete(l)
                return JSONResponse(status_code=409, content={"detail": "Task blocked after repeated attempts"})
            if l is None:
                l=Lease(task_id=tid,agent_id=a.id,token=uuid4(),expires_at=now)
                db.add(l)
            l.agent_id=a.id
            l.token=body.token or uuid4()
            if hermes(subject):
                start_work(db, p, t, subject)
            l.claim_snapshot = snapshot(db, t) if hermes(subject) else None
        elif not active or l.agent_id!=a.id or l.token!=body.token:
            raise HTTPException(409,"Lease invalid or expired")
        if hermes(subject) and action != "claim":
            if not snapshot_matches(db, t, l.claim_snapshot):
                # PB-2003: free the card at once, so the worker re-claims it and reads the new instructions
                # instead of waiting for the lease to lapse.
                db.delete(l)
                db.add(AgentEvent(project_id=pid,agent_id=a.id,task_id=tid,action="changed",note="",created_at=now))
                return JSONResponse(status_code=409, content={"detail": "Task changed since claim"})
            paused = pause_reason(db, p.workspace_id, lane_of(t.priority)) if action == "heartbeat" else None
            if paused is not None:
                # PB-2102: stop now. The card stays In progress and comes back first when the lane runs again.
                db.delete(l)
                db.add(AgentEvent(project_id=pid,agent_id=a.id,task_id=tid,action="paused",note=paused,created_at=now))
                return JSONResponse(status_code=409, content={"detail": paused})
            if action == "block":
                if not body.note.strip():
                    raise HTTPException(422, "A question or reason is required")
                park(db, p, t, subject, body.note.strip(), now)
            if action == "handoff":
                from .execution_routes import latest_execution
                work_type = db.get(TaskWorkType, tid)
                if (typed_handoff_required()
                        or work_type is not None and (work_type.mode in {"implementation", "existing_patch"} or work_type.requested_mode)
                        or latest_execution(db, tid) is not None):
                    raise HTTPException(409, "Use typed execution finish for this task")
                if not body.note.strip():
                    raise HTTPException(422, "A result is required")
                from .issue_models import TaskComment
                ensure_task_status(db, t, "verification")
                # Keep the result on this card, outside the Gitea issue outbox.
                db.add(TaskComment(task_id=tid, author=subject, author_kind="agent",
                                   body=body.note.strip(), created_at=now, issue_state=None))
                t.status, t.board_position = "verification", column_end(db, pid, "verification")
        db.add(AgentEvent(project_id=pid,agent_id=a.id,task_id=tid,action=action,note=body.note,created_at=now))
        if action in {"handoff","block"}:
            db.delete(l)
            return {"released":True}
        l.expires_at=now+timedelta(seconds=body.seconds)
        if hermes(subject) and action=="heartbeat":
            db.flush()
            # Comments by people since the claim: read them with the work pack before going on.
            return {"token":l.token,"expires_at":l.expires_at,"new_comments":comments_since_claim(db,tid,a.id,subject)}
        return {"token":l.token,"expires_at":l.expires_at}

@router.delete("/projects/{pid}/tasks/{tid}/lease",status_code=204)
def release(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    """An owner or admin takes a task back from the agent working on it, so a person can edit it right away."""
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,MANAGERS,True)
        require_human(db,p.workspace_id,subject)
        if db.scalar(select(Task.id).where(Task.id==tid,Task.project_id==pid)) is None: raise HTTPException(404,"Task not found")
        l=db.get(Lease,tid)
        if l is None: return
        db.add(AgentEvent(project_id=pid,agent_id=l.agent_id,task_id=tid,action="changed",note="Lease released by a workspace manager",created_at=datetime.now(timezone.utc)))
        db.delete(l)

@router.get("/projects/{pid}/agent-events", responses=out.returns(list[out.AgentEventOut]))
def events(pid:UUID,subject:str=Depends(identity),offset:int=0):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        # PB-1302: one query with the agent's name and the task's key and title, so the audit trail reads without ids.
        rows=db.execute(select(AgentEvent,Agent,Task).join(Agent,Agent.id==AgentEvent.agent_id).outerjoin(Task,Task.id==AgentEvent.task_id).where(AgentEvent.project_id==pid).order_by(AgentEvent.created_at.desc(),AgentEvent.id).offset(max(0,offset)).limit(100))
        return [{"id":e.id,"agent_id":e.agent_id,"agent":{"subject":a.subject,"name":a.name or a.subject},"task_id":e.task_id,
                 "task":{"id":t.id,"key":f"{p.key}-{t.number:04d}","title":t.title} if t is not None else None,
                 "action":e.action,"note":e.note,"created_at":e.created_at} for e,a,t in rows]

@router.get("/workspaces/{wid}/agents", responses=out.returns(list[out.AgentOut]))
def agents(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,{"owner","admin"})
        require_human(db,wid,subject)
        return [agent_data(a) for a in db.scalars(select(Agent).where(Agent.workspace_id==wid).order_by(Agent.subject).limit(500))]

@router.get("/projects/{pid}/agent-context/delta", responses=out.returns(out.AgentDelta))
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

@router.get("/projects/{pid}/context-changes", responses=out.returns(out.ContextChanges))
def changes(pid:UUID,subject:str=Depends(identity),after:int=0,limit:int=Query(100,ge=1,le=100)):
    from .context_changes import ContextChange
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        agent(db,p,subject)
        rows=list(db.scalars(select(ContextChange).where(ContextChange.project_id==pid,ContextChange.seq>max(0,after)).order_by(ContextChange.seq).limit(limit+1)))
        more=len(rows)>limit
        rows=rows[:limit]
        return {"changes":[{"seq":r.seq,"entity":r.entity,"operation":r.operation,"record":r.record} for r in rows],"cursor":rows[-1].seq if rows else after,"has_more":more}
