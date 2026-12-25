from collections import defaultdict
from datetime import date
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,Field
from sqlalchemy import and_,func,select,or_
from . import clock, responses as out
from .auth import identity
from .database import session_factory
from .core import get_project,READ,WRITE,task_data,TaskCreate,TaskStatus
from .core_models import Project,Task
from .task_details import TaskDependency
from .workspaces import require_membership,require_human,workspace_access
from .models import Membership
from .planning_models import Milestone,TaskPlan,SavedView,TaskTemplate,RecurringSchedule
from .recurring import instantiate_tasks

router=APIRouter(prefix="/api/v1")
MAX_VIEWS=100  # per person and workspace
MAX_TEMPLATES=200  # per workspace
class MilestoneInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    due_date:date|None=None
class PlanFields(BaseModel):
    assignee:str|None=Field(default=None,max_length=255)
    due_date:date|None=None
    milestone_id:UUID|None=None
class PlanInput(PlanFields):
    expected: PlanFields | None = None

PlanningFilter = Literal["open","blocked","overdue"]
class ViewInput(BaseModel):
    only: PlanningFilter | None = None
    name:str=Field(min_length=1,max_length=200)
    mode:Literal["inbox","mine","focus","all"]="all"
    status:Literal["inbox","backlog","ready","in_progress","verification","done","cancelled"]|None=None
    project:UUID|None=None
class TemplateInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    tasks:list[TaskCreate]=Field(min_length=1,max_length=100)

@router.post("/projects/{pid}/milestones",status_code=201, responses=out.returns(out.CreatedId, 201))
def create_milestone(pid:UUID,body:MilestoneInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        m=Milestone(project_id=pid,**body.model_dump())
        db.add(m);db.flush()
        return {"id":m.id}

@router.get("/projects/{pid}/roadmap", responses=out.returns(list[out.RoadmapMilestone]))
def roadmap(pid:UUID,subject:str=Depends(identity)):
    from .reporting import roadmap_data
    return roadmap_data(pid, subject, session_factory)


@router.put("/projects/{pid}/tasks/{tid}/plan", responses=out.returns(out.PlanOut))
def plan(pid:UUID,tid:UUID,body:PlanInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        if db.scalar(select(Task.id).where(Task.id==tid,Task.project_id==pid)) is None: raise HTTPException(404,"Task not found")
        if body.assignee: require_membership(db,p.workspace_id,body.assignee,READ,project_id=p.id)
        if body.milestone_id and db.scalar(select(Milestone.id).where(Milestone.id==body.milestone_id,Milestone.project_id==pid)) is None: raise HTTPException(404,"Milestone not found")
        row=db.get(TaskPlan,tid)
        # Compare inside the same project lock as the write, including a not-yet-created plan.
        if body.expected is not None and any(
            getattr(row, key, None) != value for key, value in body.expected.model_dump().items()
        ):
            raise HTTPException(409, "Task changed")
        if row is None: row=TaskPlan(task_id=tid);db.add(row)
        for k,v in body.model_dump(exclude={"expected"}).items(): setattr(row,k,v)
        return body.model_dump(mode="json",exclude={"expected"})

def card_counts(db, ids):
    """Finished and total checklist items, and comments, per task id."""
    from sqlalchemy import func
    from .issue_models import TaskComment
    from .task_details import ChecklistItem

    if not ids:
        return {}, {}
    checklist = {
        tid: (done, total)
        for tid, done, total in db.execute(
            select(ChecklistItem.task_id, func.count().filter(ChecklistItem.done.is_(True)), func.count())
            .where(ChecklistItem.task_id.in_(ids)).group_by(ChecklistItem.task_id)
        )
    }
    comments = dict(db.execute(
        select(TaskComment.task_id, func.count()).where(TaskComment.task_id.in_(ids)).group_by(TaskComment.task_id)
    ).all())
    return checklist, comments


@router.get("/workspaces/{wid}/planning", responses=out.returns(out.PlanningPage | out.PlannedCardPage))
def planning(wid: UUID, subject: str = Depends(identity), mode: Literal["inbox","mine","focus","all"]="all",
             offset: int = 0, project: UUID | None = None, status: TaskStatus | None = None,
             only: PlanningFilter | None = None, compact: bool = False, limit: int = 100, brief: bool = False):
    """Filter before pagination. Cards opt out of full descriptions, which can be 20k each."""
    from .dashboard import blocked_condition, focus_condition
    from sqlalchemy.orm import load_only

    with session_factory()() as db:
        _, agent = workspace_access(db, wid, subject, READ)
        compact = compact or brief
        q = (select(Task, Project, TaskPlan)
             .join(Project, Project.id == Task.project_id)
             .outerjoin(TaskPlan, TaskPlan.task_id == Task.id)
             .where(Project.workspace_id == wid))
        # An archived project stays out of every combined list; asked for by name, its board is still readable.
        if project is None:
            q = q.where(Project.status != "archived")
        if compact:
            q = q.options(load_only(Task.id, Task.project_id, Task.number, Task.title, Task.status, Task.priority,
                                    Task.board_position), load_only(Project.id, Project.key, Project.name))
        if agent is not None and agent.project_ids is not None:
            q = q.where(Project.id.in_([UUID(v) for v in agent.project_ids]))
        if project is not None:
            q = q.where(Project.id == project)
        if status:
            q = q.where(Task.status == status)
        if mode == "inbox":
            q = q.where(Task.status == "inbox")
        if mode in {"mine","focus"}:
            q = q.where(TaskPlan.assignee == subject)
        if mode in {"mine","focus"} or only:
            q = q.where(Task.status.not_in(["done","cancelled"]))
        if mode == "focus":
            q = q.where(focus_condition(clock.today()))
        if only == "overdue":
            q = q.where(TaskPlan.due_date < clock.today())
        if only == "blocked":
            q = q.where(blocked_condition())
        from .core import historical_done
        q = q.add_columns(blocked_condition().label("blocked"), historical_done(), Task.blocker)
        limit = max(1, min(500 if compact else 100, limit))
        rows = list(db.execute(q.order_by(TaskPlan.due_date.asc().nulls_last(), Project.name, Task.number, Task.id)
                               .offset(max(0,offset)).limit(limit + 1)))
        # PB-1701: what a board card shows besides its title. Two grouped counts for the whole page, not one per card.
        checklist, comments = card_counts(db, [row[0].id for row in rows[:limit]]) if compact else ({}, {})
        tasks = []
        waiting = {}
        blocked_ids = [r[0].id for r in rows[:limit] if r[3]]
        if blocked_ids:
            for task_id, dep in db.execute(select(TaskDependency.task_id, Task)
                    .join(Task, Task.id == TaskDependency.prerequisite_id)
                    .where(TaskDependency.task_id.in_(blocked_ids), Task.status != "done").order_by(Task.number)):
                waiting.setdefault(task_id, []).append({"id": dep.id, "number": dep.number})
        for t, p, plan, blocked, historic, reason in rows[:limit]:
            fields = ({"id": t.id, "project_id": p.id, "key": f"{p.key}-{t.number:04d}", "title": t.title,
                       "priority": t.priority, "status": t.status, "board_position": t.board_position,
                       "checklist_done": checklist.get(t.id, (0, 0))[0], "checklist_total": checklist.get(t.id, (0, 0))[1],
                       "comments": comments.get(t.id, 0)}
                      if compact else task_data(t,p))
            tasks.append({**fields, "project": p.name, "assignee": plan.assignee if plan else None,
                          "due_date": plan.due_date if plan else None, "milestone_id": plan.milestone_id if plan else None,
                          "blocked": bool(blocked), **({"historical_done": True} if historic else {}),
                          **({"waiting": waiting.get(t.id, []), "reason": reason} if blocked else {})})
        return {"tasks": tasks, "has_more": len(rows)>limit, "next_offset": offset + limit if len(rows)>limit else None}

@router.get("/workspaces/{wid}/saved-views", responses=out.returns(list[out.SavedViewOut]))
def views(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [{"id":v.id,"name":v.name,**v.filters} for v in db.scalars(select(SavedView).where(SavedView.workspace_id==wid,SavedView.subject==subject).order_by(SavedView.name).limit(MAX_VIEWS))]

@router.post("/workspaces/{wid}/saved-views",status_code=201, responses=out.returns(out.StoredView, 201))
def save_view(wid:UUID,body:ViewInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,READ)
        from sqlalchemy.dialects.postgresql import insert
        names=set(db.scalars(select(SavedView.name).where(SavedView.workspace_id==wid,SavedView.subject==subject)))
        if body.name not in names and len(names)>=MAX_VIEWS: raise HTTPException(409,"Too many saved views; delete one first")
        stmt=insert(SavedView).values(workspace_id=wid,subject=subject,name=body.name,filters=body.model_dump(mode="json",exclude={"name"}))
        db.execute(stmt.on_conflict_do_update(index_elements=["workspace_id","subject","name"],set_={"filters":stmt.excluded.filters}))
        return body.model_dump(mode="json")

@router.post("/workspaces/{wid}/templates",status_code=201, responses=out.returns(out.CreatedId, 201))
def template(wid:UUID,body:TemplateInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,WRITE)
        require_human(db,wid,subject)
        if db.scalar(select(func.count()).select_from(TaskTemplate).where(TaskTemplate.workspace_id==wid))>=MAX_TEMPLATES: raise HTTPException(409,"Too many templates; delete one first")
        t=TaskTemplate(workspace_id=wid,name=body.name,tasks=[v.model_dump() for v in body.tasks])
        db.add(t);db.flush()
        return {"id":t.id}

@router.post("/projects/{pid}/templates/{template_id}/apply",status_code=201, responses=out.returns(list[out.TaskFull], 201))
def apply_template(pid:UUID,template_id:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        template=db.scalar(select(TaskTemplate).where(TaskTemplate.id==template_id,TaskTemplate.workspace_id==p.workspace_id))
        if template is None: raise HTTPException(404,"Template not found")
        return [task_data(task, p) for task in instantiate_tasks(db, p, template)]


@router.get("/workspaces/{wid}/templates", responses=out.returns(list[out.TemplateOut]))
def templates(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [{"id":t.id,"name":t.name,"tasks":t.tasks} for t in db.scalars(select(TaskTemplate).where(TaskTemplate.workspace_id==wid).order_by(TaskTemplate.name).limit(MAX_TEMPLATES))]

@router.delete("/workspaces/{wid}/saved-views/{vid}",status_code=204)
def delete_view(wid:UUID,vid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,READ)
        v=db.scalar(select(SavedView).where(SavedView.id==vid,SavedView.workspace_id==wid,SavedView.subject==subject))
        if v is None: raise HTTPException(404,"View not found")
        db.delete(v)

@router.put("/projects/{pid}/milestones/{mid}", responses=out.returns(out.MilestoneOut))
def update_milestone(pid:UUID,mid:UUID,body:MilestoneInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        m=db.scalar(select(Milestone).where(Milestone.id==mid,Milestone.project_id==pid))
        if m is None: raise HTTPException(404,"Milestone not found")
        for k,v in body.model_dump().items(): setattr(m,k,v)
        return {"id":m.id,**body.model_dump()}

@router.get("/workspaces/{wid}/portfolio", responses=out.returns(list[out.PortfolioProject]))
def portfolio(wid:UUID,subject:str=Depends(identity),offset:int=Query(0,ge=0),limit:int=Query(500,ge=1,le=500)):
    from .reporting import portfolio_data
    return portfolio_data(wid, subject, session_factory, offset, limit)

class Member(BaseModel):
    subject:str
    role:str
    display_name:str|None
    # PB-1401: what to show: the member's own display name, else the agent's name, else the subject.
    name:str
    kind:Literal["member","agent"]

@router.get("/workspaces/{wid}/planning-members",response_model=list[Member])
def planning_members(wid:UUID,subject:str=Depends(identity)):
    from .agent_models import Agent
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        rows=db.execute(select(Membership,Agent.id,Agent.name).outerjoin(Agent,and_(Agent.workspace_id==Membership.workspace_id,Agent.subject==Membership.subject)).where(Membership.workspace_id==wid))
        members=[{"subject":m.subject,"role":m.role,"display_name":m.display_name,"name":m.display_name or agent_name or m.subject,
                  "kind":"member" if agent_id is None else "agent"} for m,agent_id,agent_name in rows]
        return sorted(members,key=lambda m:(m["kind"]=="agent",m["name"].casefold(),m["subject"]))

@router.delete("/workspaces/{wid}/templates/{template_id}",status_code=204)
def delete_template(wid:UUID,template_id:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,WRITE)
        require_human(db,wid,subject)
        t=db.scalar(select(TaskTemplate).where(TaskTemplate.id==template_id,TaskTemplate.workspace_id==wid).with_for_update())
        if t is None: raise HTTPException(404,"Template not found")
        if db.scalar(select(RecurringSchedule.id).where(RecurringSchedule.template_id == template_id).limit(1)) is not None:
            raise HTTPException(409, "Remove recurring schedules before deleting this template")
        db.delete(t)

@router.delete("/projects/{pid}/milestones/{mid}",status_code=204)
def delete_milestone(pid:UUID,mid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        m=db.scalar(select(Milestone).where(Milestone.id==mid,Milestone.project_id==pid))
        if m is None: raise HTTPException(404,"Milestone not found")
        if db.scalar(select(TaskPlan.task_id).where(TaskPlan.milestone_id==mid).limit(1)) is not None:
            raise HTTPException(409,"Unlink milestone tasks first")
        db.delete(m)

@router.get("/projects/{pid}/tasks/{tid}/plan", responses=out.returns(out.PlanOut))
def read_plan(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        if db.scalar(select(Task.id).where(Task.id==tid,Task.project_id==pid)) is None:raise HTTPException(404,"Task not found")
        plan=db.get(TaskPlan,tid)
        return {"assignee":plan.assignee if plan else None,"due_date":plan.due_date if plan else None,"milestone_id":plan.milestone_id if plan else None}


@router.get("/workspaces/{wid}/unowned-critical", responses=out.returns(out.CountOut))
def unowned_critical(wid:UUID,subject:str=Depends(identity)):
    """PB-1411: open critical tasks nobody owns, so an empty Focus never says 'nothing to do' next to them."""
    from sqlalchemy import func
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        count=db.scalar(select(func.count()).select_from(Task).join(Project,Project.id==Task.project_id).outerjoin(TaskPlan,TaskPlan.task_id==Task.id)
            .where(Project.workspace_id==wid,Project.status!="archived",Task.priority=="critical",Task.status.not_in(["done","cancelled"]),TaskPlan.assignee.is_(None)))
        return {"count":count or 0}


@router.get("/projects/{pid}/dependencies", responses=out.returns(out.DependencyPage))
def dependencies(pid: UUID, subject: str = Depends(identity), offset: int = Query(0, ge=0)):
    with session_factory()() as db:
        project = get_project(db, pid, subject, READ)
        has_prerequisites = select(TaskDependency.task_id).where(TaskDependency.task_id == Task.id).exists()
        tasks = list(db.scalars(
            select(Task).where(Task.project_id == pid, or_(Task.parent_id.is_not(None), Task.blocker.is_not(None), has_prerequisites))
            .order_by(Task.number).offset(offset).limit(101)
        ))
        page = tasks[:100]
        parent_ids = {task.parent_id for task in page if task.parent_id}
        parents = {
            parent.id: parent
            for parent in db.scalars(select(Task).where(Task.project_id == pid, Task.id.in_(parent_ids)))
        }
        prerequisites = defaultdict(list)
        for task_id, target in db.execute(
            select(TaskDependency.task_id, Task)
            .join(Task, Task.id == TaskDependency.prerequisite_id)
            .where(Task.project_id == pid, TaskDependency.task_id.in_([task.id for task in page]))
            .order_by(Task.number)
        ):
            prerequisites[task_id].append(target)

        def link(task):
            return {"id": task.id, "key": f"{project.key}-{task.number:04d}", "title": task.title}

        return {"tasks": [
            {
                "task": link(task),
                "parent": link(parents[task.parent_id]) if task.parent_id in parents else None,
                "prerequisites": [link(target) for target in prerequisites[task.id]],
                "blocker": task.blocker,
            }
            for task in page
        ], "has_more": len(tasks) > 100}

@router.get("/workspaces/{wid}/completed-today", responses=out.returns(list[out.CompletedTask]))
def completed_today(wid: UUID, project: UUID | None = None, subject: str = Depends(identity)):
    """Five of my assigned tasks most recently completed today, excluding reopens and edits after completion."""
    from datetime import datetime, time, timezone
    from sqlalchemy import String, cast, func
    from sqlalchemy.orm import aliased
    from .activity_feed import row_key
    from .context_changes import ContextChange as Change

    start = datetime.combine(clock.today(), time.min, tzinfo=clock.zone()).astimezone(timezone.utc)
    with session_factory()() as db:
        require_membership(db, wid, subject, READ)
        previous = aliased(Change)
        prior_status = (select(previous.record["status"].as_string())
                        .where(previous.project_id == Change.project_id, previous.entity == Change.entity,
                               row_key(previous.record) == row_key(Change.record), previous.seq < Change.seq)
                        .order_by(previous.seq.desc()).limit(1).correlate(Change).scalar_subquery())
        q = (select(Task.id, Task.project_id, Task.title)
             .join(Project, Project.id == Task.project_id)
             .join(TaskPlan, TaskPlan.task_id == Task.id)
             .join(Change, and_(Change.project_id == Task.project_id,
                                func.replace(Change.record["id"].as_string(), "-", "") ==
                                func.replace(cast(Task.id, String), "-", "")))
             .where(Project.workspace_id == wid, Project.status != "archived", Task.status == "done",
                    TaskPlan.assignee == subject, Change.entity == "task", Change.recorded_at >= start,
                    Change.record["status"].as_string() == "done", prior_status != "done"))
        if project is not None:
            q = q.where(Project.id == project)
        return [{"id": t.id, "project_id": t.project_id, "title": t.title} for t in
                db.execute(q.group_by(Task.id, Task.project_id, Task.title).order_by(func.max(Change.seq).desc()).limit(5))]
