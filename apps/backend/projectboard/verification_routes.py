from datetime import datetime,timezone
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Header
from pydantic import BaseModel,Field
from sqlalchemy import select
from .auth import identity
from .database import session_factory
from .core import get_project,READ,WRITE
from .core_models import Task
from .workspaces import require_human,require_membership
from .lease_guard import enforce_lease
from .verification_models import Criterion,Evidence,Review
from .verification_engine import evaluate

router=APIRouter(prefix="/api/v1")
class CriterionInput(BaseModel):
    description:str=Field(min_length=1,max_length=10000)
    required:bool=True
class EvidenceInput(BaseModel):
    kind:Literal["test","commit","ci","log","document","manual"]
    reference:str=Field(min_length=1,max_length=10000)
class ReviewInput(BaseModel):
    decision:Literal["approved","rejected"]
    note:str=Field(min_length=1,max_length=10000)

def scope(db,pid,tid,subject,write=False):
    p=get_project(db,pid,subject,WRITE if write else READ,write)
    t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
    if t is None: raise HTTPException(404,"Task not found")
    if write and (p.status=="archived" or t.status in {"done","cancelled"}): raise HTTPException(409,"Task closed")
    return p,t

@router.get("/projects/{pid}/tasks/{tid}/verification")
def status(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        scope(db,pid,tid,subject)
        return evaluate(db,tid)

@router.post("/projects/{pid}/tasks/{tid}/criteria",status_code=201)
def criterion(pid:UUID,tid:UUID,body:CriterionInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        c=Criterion(task_id=tid,**body.model_dump())
        db.add(c);db.flush()
        return {"id":c.id}

@router.post("/projects/{pid}/tasks/{tid}/criteria/{cid}/evidence",status_code=201)
def submit(pid:UUID,tid:UUID,cid:UUID,body:EvidenceInput,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        enforce_lease(db,p,tid,subject,x_task_lease)
        c=db.scalar(select(Criterion).where(Criterion.id==cid,Criterion.task_id==tid,Criterion.active.is_(True)))
        if c is None: raise HTTPException(404,"Criterion not found")
        e=Evidence(criterion_id=cid,submitted_by=subject,created_at=datetime.now(timezone.utc),**body.model_dump())
        db.add(e);db.flush()
        return {"id":e.id}

@router.post("/projects/{pid}/tasks/{tid}/evidence/{eid}/reviews",status_code=201)
def review(pid:UUID,tid:UUID,eid:UUID,body:ReviewInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        e=db.scalar(select(Evidence).join(Criterion).where(Evidence.id==eid,Criterion.task_id==tid))
        if e is None: raise HTTPException(404,"Evidence not found")
        if e.submitted_by==subject: raise HTTPException(403,"Independent review required")
        r=Review(evidence_id=eid,reviewer=subject,created_at=datetime.now(timezone.utc),**body.model_dump())
        db.add(r);db.flush()
        return {"id":r.id}

@router.get("/projects/{pid}/verification-report")
def report(pid:UUID,subject:str=Depends(identity),offset:int=0):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        tasks=list(db.scalars(select(Task).where(Task.project_id==pid).order_by(Task.number).offset(max(0,offset)).limit(101)))
        return {"tasks":[{"id":t.id,"title":t.title,"status":t.status,**evaluate(db,t.id)} for t in tasks[:100]],"has_more":len(tasks)>100}

@router.post("/projects/{pid}/tasks/{tid}/criteria/{cid}/revision",status_code=201)
def revise(pid:UUID,tid:UUID,cid:UUID,body:CriterionInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        old=db.scalar(select(Criterion).where(Criterion.id==cid,Criterion.task_id==tid,Criterion.active.is_(True)))
        if old is None: raise HTTPException(404,"Active criterion not found")
        old.active=False
        c=Criterion(task_id=tid,supersedes_id=old.id,**body.model_dump())
        db.add(c);db.flush()
        return {"id":c.id,"supersedes_id":old.id}

@router.post("/projects/{pid}/tasks/{tid}/evidence/{eid}/revoke",status_code=201)
def revoke(pid:UUID,tid:UUID,eid:UUID,body:ReviewInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        e=db.scalar(select(Evidence).join(Criterion).where(Evidence.id==eid,Criterion.task_id==tid,Criterion.active.is_(True)))
        if t is None or e is None: raise HTTPException(404,"Evidence not found")
        if p.status=="archived" or t.status=="cancelled": raise HTTPException(409,"Task unavailable")
        if body.decision!="rejected" or e.submitted_by==subject: raise HTTPException(403,"Independent rejection required")
        from .agent_models import Lease
        lease=db.get(Lease,tid)
        if lease is not None:
            expiry=lease.expires_at
            if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
            if expiry>datetime.now(timezone.utc): raise HTTPException(409,"Release task lease first")
            db.delete(lease)
        r=Review(evidence_id=eid,reviewer=subject,decision="rejected",note=body.note,created_at=datetime.now(timezone.utc))
        db.add(r);db.flush()
        if t.status=="done" and not evaluate(db,tid)["passed"]: t.status="verification"
        return {"id":r.id,"task_status":t.status}

class AttestationInput(BaseModel):
    repository_id:UUID
    sha:str=Field(pattern=r"^[a-fA-F0-9]{40}$")
    kind:Literal["commit","ci"]

@router.post("/projects/{pid}/tasks/{tid}/criteria/{cid}/attest",status_code=201)
def attest_evidence(pid:UUID,tid:UUID,cid:UUID,body:AttestationInput,subject:str=Depends(identity)):
    import httpx
    from .repository_models import Repository,ProjectRepository
    from .repository_routes import provider_access
    from .attestation import attest, ci_requirements
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        c=db.scalar(select(Criterion).where(Criterion.id==cid,Criterion.task_id==tid,Criterion.active.is_(True)))
        repo=db.scalar(select(Repository).join(ProjectRepository).where(Repository.id==body.repository_id,Repository.workspace_id==p.workspace_id,ProjectRepository.project_id==pid))
        if c is None or repo is None: raise HTTPException(404,"Criterion or linked repository not found")
        provider=provider_access(subject,repo.provider)
        if provider.base!=repo.instance: raise HTTPException(409,"Provider instance mismatch")
        try:
            required=ci_requirements(repo.provider,repo.full_name) if body.kind=="ci" else ()
            verified=attest(provider,repo.full_name,body.sha,body.kind,required)
        except (httpx.HTTPError,ValueError): raise HTTPException(502,"Provider attestation failed") from None
        if not verified: raise HTTPException(409,"Provider did not confirm evidence")
        e=Evidence(criterion_id=cid,kind=body.kind,reference=f"{repo.provider}:{repo.full_name}@{body.sha}",attestation={**verified,"provider":repo.provider,"repository_id":str(repo.id),"verified_at":datetime.now(timezone.utc).isoformat()},submitted_by=subject,created_at=datetime.now(timezone.utc))
        db.add(e);db.flush()
        return {"id":e.id,"provider_verified":True,"review_required":True}

@router.get("/projects/{pid}/release-readiness")
def readiness(pid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        counts={"total":0,"done":0,"verified":0,"blocked":0}
        for t in db.scalars(select(Task).where(Task.project_id==pid,Task.status!="cancelled")):
            counts["total"]+=1
            counts["done"]+=int(t.status=="done")
            passed=evaluate(db,t.id)["passed"]
            counts["verified"]+=int(passed)
            counts["blocked"]+=int(not passed or bool(t.blocker))
        return {**counts,"ready":counts["total"]>0 and counts["done"]==counts["total"] and counts["blocked"]==0}
