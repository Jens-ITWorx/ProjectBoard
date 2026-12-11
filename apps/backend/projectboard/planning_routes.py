from collections import defaultdict
from datetime import date
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,Field
from sqlalchemy import select,or_
from .auth import identity
from .database import session_factory
from .core import get_project,READ,WRITE,task_data,TaskCreate
from .core_models import Project,Task
from .task_details import TaskDependency
from .workspaces import require_membership,require_human,workspace_access
from .models import Membership
from .planning_models import Milestone,TaskPlan,SavedView,TaskTemplate,RecurringSchedule
from .recurring import instantiate_tasks

router=APIRouter(prefix="/api/v1")
class MilestoneInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    due_date:date|None=None
class PlanInput(BaseModel):
    assignee:str|None=Field(default=None,max_length=255)
    due_date:date|None=None
    milestone_id:UUID|None=None
class ViewInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    mode:Literal["inbox","mine","focus","all"]="all"
    status:Literal["inbox","backlog","ready","in_progress","verification","done","cancelled"]|None=None
class TemplateInput(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    tasks:list[TaskCreate]=Field(min_length=1,max_length=100)

@router.post("/projects/{pid}/milestones",status_code=201)
def create_milestone(pid:UUID,body:MilestoneInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        m=Milestone(project_id=pid,**body.model_dump())
        db.add(m);db.flush()
        return {"id":m.id}

@router.get("/projects/{pid}/roadmap")
def roadmap(pid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        rows = db.execute(
            select(Milestone, Task)
            .outerjoin(TaskPlan, TaskPlan.milestone_id == Milestone.id)
            .outerjoin(Task, (Task.id == TaskPlan.task_id) & (Task.project_id == pid))
            .where(Milestone.project_id == pid)
            .order_by(Milestone.due_date, Milestone.id, Task.number)
        )
        milestones = {}
        for milestone, task in rows:
            if milestone.id not in milestones:
                milestones[milestone.id] = {
                    "id": milestone.id,
                    "name": milestone.name,
                    "due_date": milestone.due_date,
                    "tasks": [],
                }
            if task is not None:
                milestones[milestone.id]["tasks"].append({"id": task.id, "title": task.title, "status": task.status})
        return list(milestones.values())


@router.put("/projects/{pid}/tasks/{tid}/plan")
def plan(pid:UUID,tid:UUID,body:PlanInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        if db.scalar(select(Task.id).where(Task.id==tid,Task.project_id==pid)) is None: raise HTTPException(404,"Task not found")
        if body.assignee: require_membership(db,p.workspace_id,body.assignee,READ,project_id=p.id)
        if body.milestone_id and db.scalar(select(Milestone.id).where(Milestone.id==body.milestone_id,Milestone.project_id==pid)) is None: raise HTTPException(404,"Milestone not found")
        row=db.get(TaskPlan,tid)
        if row is None: row=TaskPlan(task_id=tid);db.add(row)
        for k,v in body.model_dump().items(): setattr(row,k,v)
        return body.model_dump()

@router.get("/workspaces/{wid}/planning")
def planning(wid:UUID,subject:str=Depends(identity),mode:Literal["inbox","mine","focus","all"]="all",offset:int=0,
             limit:int=Query(100,ge=1,le=100),brief:bool=False):
    with session_factory()() as db:
        _, agent = workspace_access(db,wid,subject,READ)
        q=select(Task,Project,TaskPlan).join(Project,Project.id==Task.project_id).outerjoin(TaskPlan,TaskPlan.task_id==Task.id).where(Project.workspace_id==wid,Project.status!="archived")
        if agent is not None and agent.project_ids is not None:
            q=q.where(Project.id.in_([UUID(value) for value in agent.project_ids]))
        if mode=="inbox": q=q.where(Task.status=="inbox")
        if mode in {"mine","focus"}: q=q.where(TaskPlan.assignee==subject,Task.status.not_in(["done","cancelled"]))
        if mode=="focus": q=q.where(or_(Task.priority.in_(["critical","high"]),TaskPlan.due_date<=date.today()))
        offset=max(0,offset)
        rows=list(db.execute(q.order_by(TaskPlan.due_date.asc().nulls_last(),Task.id).offset(offset).limit(limit+1)))
        tasks=[{**task_data(t,p),"project":p.name,"assignee":plan.assignee if plan else None,"due_date":plan.due_date if plan else None,"milestone_id":plan.milestone_id if plan else None} for t,p,plan in rows[:limit]]
        if brief:
            for task in tasks: del task["description"]
        return {"tasks":tasks,"has_more":len(rows)>limit,"next_offset":offset+limit if len(rows)>limit else None}

@router.get("/workspaces/{wid}/saved-views")
def views(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [{"id":v.id,"name":v.name,**v.filters} for v in db.scalars(select(SavedView).where(SavedView.workspace_id==wid,SavedView.subject==subject))]

@router.post("/workspaces/{wid}/saved-views",status_code=201)
def save_view(wid:UUID,body:ViewInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,READ)
        from sqlalchemy.dialects.postgresql import insert
        stmt=insert(SavedView).values(workspace_id=wid,subject=subject,name=body.name,filters=body.model_dump(exclude={"name"}))
        db.execute(stmt.on_conflict_do_update(index_elements=["workspace_id","subject","name"],set_={"filters":stmt.excluded.filters}))
        return body.model_dump()

@router.post("/workspaces/{wid}/templates",status_code=201)
def template(wid:UUID,body:TemplateInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,WRITE)
        require_human(db,wid,subject)
        t=TaskTemplate(workspace_id=wid,name=body.name,tasks=[v.model_dump() for v in body.tasks])
        db.add(t);db.flush()
        return {"id":t.id}

@router.post("/projects/{pid}/templates/{template_id}/apply",status_code=201)
def apply_template(pid:UUID,template_id:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        template=db.scalar(select(TaskTemplate).where(TaskTemplate.id==template_id,TaskTemplate.workspace_id==p.workspace_id))
        if template is None: raise HTTPException(404,"Template not found")
        return [task_data(task, p) for task in instantiate_tasks(db, p, template)]


@router.get("/workspaces/{wid}/templates")
def templates(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [{"id":t.id,"name":t.name,"tasks":t.tasks} for t in db.scalars(select(TaskTemplate).where(TaskTemplate.workspace_id==wid).order_by(TaskTemplate.name))]

@router.delete("/workspaces/{wid}/saved-views/{vid}",status_code=204)
def delete_view(wid:UUID,vid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,READ)
        v=db.scalar(select(SavedView).where(SavedView.id==vid,SavedView.workspace_id==wid,SavedView.subject==subject))
        if v is None: raise HTTPException(404,"View not found")
        db.delete(v)

@router.put("/projects/{pid}/milestones/{mid}")
def update_milestone(pid:UUID,mid:UUID,body:MilestoneInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        m=db.scalar(select(Milestone).where(Milestone.id==mid,Milestone.project_id==pid))
        if m is None: raise HTTPException(404,"Milestone not found")
        for k,v in body.model_dump().items(): setattr(m,k,v)
        return {"id":m.id,**body.model_dump()}

@router.get("/workspaces/{wid}/portfolio")
def portfolio(wid:UUID,subject:str=Depends(identity),offset:int=Query(0,ge=0),limit:int|None=Query(None,ge=1,le=100)):
    from sqlalchemy import func,case
    with session_factory()() as db:
        _, agent = workspace_access(db,wid,subject,READ)
        query=select(Project.id,Project.name,Project.status,func.count(Task.id),func.sum(case((Task.status=="done",1),else_=0)),func.sum(case((Task.blocker.is_not(None),1),else_=0))).outerjoin(Task,Task.project_id==Project.id).where(Project.workspace_id==wid)
        if agent is not None and agent.project_ids is not None:
            query=query.where(Project.id.in_([UUID(value) for value in agent.project_ids]))
        query=query.group_by(Project.id,Project.name,Project.status).order_by(Project.name,Project.id).offset(offset)
        if limit is not None:
            query=query.limit(limit)
        rows=db.execute(query)
        return [{"id":pid,"name":name,"status":status,"total":total,"done":done,"blocked":blocked} for pid,name,status,total,done,blocked in rows]

@router.get("/workspaces/{wid}/planning-members")
def planning_members(wid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [{"subject":m.subject,"role":m.role} for m in db.scalars(select(Membership).where(Membership.workspace_id==wid).order_by(Membership.subject))]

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

@router.get("/projects/{pid}/tasks/{tid}/plan")
def read_plan(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        if db.scalar(select(Task.id).where(Task.id==tid,Task.project_id==pid)) is None:raise HTTPException(404,"Task not found")
        plan=db.get(TaskPlan,tid)
        return {"assignee":plan.assignee if plan else None,"due_date":plan.due_date if plan else None,"milestone_id":plan.milestone_id if plan else None}


@router.get("/projects/{pid}/dependencies")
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
