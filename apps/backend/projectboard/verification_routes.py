from datetime import datetime,timezone
from uuid import UUID
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Header
from pydantic import BaseModel,Field,model_validator
from sqlalchemy import and_,select
from . import responses as out
from .auth import identity,is_delegated,person
from .database import session_factory
from .core import get_project,READ,WRITE
from .core_models import Task
from .workspaces import require_human,require_membership
from .lease_guard import enforce_lease
from .verification_models import Criterion,Evidence,Review
from .verification_engine import evaluate,evaluate_many,restart_verification

router=APIRouter(prefix="/api/v1")
class CriterionInput(BaseModel):
    description:str=Field(min_length=1,max_length=10000)
    required:bool=True
class EvidenceInput(BaseModel):
    kind:Literal["test","commit","ci","log","document","manual"]
    reference:str=Field(min_length=1,max_length=10000)
class ReviewInput(BaseModel):
    decision:Literal["approved","rejected"]
    # PB-1403: a reason is required to reject; approving may simply confirm the evidence.
    note:str=Field(default="",max_length=10000)
    @model_validator(mode="after")
    def reason_for_rejection(self):
        if self.decision=="rejected" and not self.note.strip(): raise ValueError("A reason is required to reject")
        return self

REVIEWER_ROLES={"owner","admin"}

def reviewers(db,wid):
    """Human owners and admins of the workspace: the people who may review evidence. A delegated client never may,
    whatever its role, so it must not count as the independent reviewer that someone has to wait for."""
    from .agent_models import Agent
    from .models import Membership
    managers=db.scalars(select(Membership.subject)
        .outerjoin(Agent,and_(Agent.workspace_id==Membership.workspace_id,Agent.subject==Membership.subject))
        .where(Membership.workspace_id==wid,Membership.role.in_(REVIEWER_ROLES),Agent.id.is_(None)).order_by(Membership.subject))
    return [subject for subject in managers if not is_delegated(subject)]

def viewer(db,wid,subject):
    """PB-1403: what the caller may do, so the UI offers only what the server accepts. `solo`: the caller is the
    workspace's only possible reviewer, so they may review their own evidence; such reviews are marked self_review."""
    from .workspaces import access
    member,agent=access(db,wid,subject)
    role=member.role if member else ""
    can_review=role in REVIEWER_ROLES and agent is None
    others=[r for r in reviewers(db,wid) if r!=subject]
    return {"subject":subject,"role":role,"can_submit":role in WRITE,"can_review":can_review,"can_manage":can_review,
            "solo":can_review and not others,"reviewers":others}

def own_review(db,wid,subject,body):
    """Reviewing one's own evidence: refused while someone else can review; otherwise allowed with a written note."""
    if not viewer(db,wid,subject)["solo"]: raise HTTPException(403,"Independent review required")
    if not body.note.strip(): raise HTTPException(422,"Explain how you checked your own evidence")

def scope(db,pid,tid,subject,write=False):
    p=get_project(db,pid,subject,WRITE if write else READ,write)
    t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
    if t is None: raise HTTPException(404,"Task not found")
    if write and (p.status=="archived" or t.status in {"done","cancelled"}): raise HTTPException(409,"Task closed")
    return p,t

@router.get("/projects/{pid}/tasks/{tid}/verification", responses=out.returns(out.VerificationOut))
def status(pid:UUID,tid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db:
        p,_=scope(db,pid,tid,subject)
        from .execution_routes import latest_execution, public_job, work_type_data
        result = {**evaluate(db,tid),"viewer":viewer(db,p.workspace_id,subject), **work_type_data(db, tid)}
        job = latest_execution(db, tid)
        if job is not None:
            result["execution"] = public_job(job)
        return result

@router.post("/projects/{pid}/tasks/{tid}/criteria",status_code=201, responses=out.returns(out.CreatedId, 201))
def criterion(pid:UUID,tid:UUID,body:CriterionInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        c=Criterion(task_id=tid,**body.model_dump())
        db.add(c);db.flush()
        return {"id":c.id}

def evidence_scope(db,pid,tid,cid,body,subject,token):
    """Whether this caller may submit this evidence now. Returns what to confirm at the provider for a worker's CI
    claim (target, candidate, branch), else None."""
    p,t=scope(db,pid,tid,subject,True)
    enforce_lease(db,p,tid,subject,token)
    c=db.scalar(select(Criterion).where(Criterion.id==cid,Criterion.task_id==tid,Criterion.active.is_(True)))
    if c is None: raise HTTPException(404,"Criterion not found")
    from .auth import hermes
    from .execution_contract import typed_handoff_required
    from .execution_routes import current_context, latest_execution, provider_target
    if not hermes(subject) or body.kind not in {"test", "commit", "ci"}: return None
    job = latest_execution(db, tid)
    if job is None and not typed_handoff_required(): return None
    if job is None or job.state != "validated" or not job.receipt or not current_context(db, p, t, job):
        raise HTTPException(409, "Actual validated execution receipt required")
    sha = job.receipt["candidate_sha"]
    # The reference is tied to the durable receipt, not a model's free-text claim.
    if body.reference != f"execution:{job.id}@{sha}":
        raise HTTPException(422, "Use the exact execution receipt reference")
    return (provider_target(db, job), sha, job.receipt["branch"]) if body.kind == "ci" else None

@router.post("/projects/{pid}/tasks/{tid}/criteria/{cid}/evidence",status_code=201, responses=out.returns(out.CreatedId, 201))
def submit(pid:UUID,tid:UUID,cid:UUID,body:EvidenceInput,subject:str=Depends(identity),x_task_lease:str|None=Header(None)):
    from .execution_routes import provider_evidence
    def store(db):
        e=Evidence(criterion_id=cid,submitted_by=subject,created_at=datetime.now(timezone.utc),**body.model_dump())
        db.add(e);db.flush()
        return {"id":e.id}
    with session_factory()() as db,db.begin():
        check=evidence_scope(db,pid,tid,cid,body,subject,x_task_lease)
        if check is None: return store(db)
    # PB-2102: ask Gitea without holding the project; then check again, because it may have changed meanwhile.
    if not provider_evidence(*check,check_ci=True)["ci"]: raise HTTPException(409,"Exact required CI is not independently confirmed")
    with session_factory()() as db,db.begin():
        if evidence_scope(db,pid,tid,cid,body,subject,x_task_lease)!=check: raise HTTPException(409,"Execution changed during the CI check")
        return store(db)

@router.post("/projects/{pid}/tasks/{tid}/evidence/{eid}/reviews",status_code=201, responses=out.returns(out.CreatedId, 201))
def review(pid:UUID,tid:UUID,eid:UUID,body:ReviewInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        e=db.scalar(select(Evidence).join(Criterion).where(Evidence.id==eid,Criterion.task_id==tid,Criterion.active.is_(True)))
        if e is None: raise HTTPException(404,"Evidence not found")
        own=person(e.submitted_by)==person(subject)
        if own: own_review(db,p.workspace_id,subject,body)
        r=Review(evidence_id=eid,reviewer=subject,created_at=datetime.now(timezone.utc),self_review=own,**body.model_dump())
        db.add(r);db.flush()
        if body.decision=="rejected":
            back_to_hermes(db,pid,t)
        return {"id":r.id}


def back_to_hermes(db,pid,task):
    """PB-2003: a rejected result on Hermes' card goes straight back to Hermes, In progress, where it resumes the card
    and reads the rejection reason in its work pack. Other cards stay where the reviewer put them."""
    from .auth import hermes
    from .core import column_end
    from .planning_models import TaskPlan
    plan=db.get(TaskPlan,task.id)
    if task.status=="verification" and plan is not None and hermes(plan.assignee or "") and not task.blocker:
        task.status,task.board_position="in_progress",column_end(db,pid,"in_progress")

@router.get("/projects/{pid}/verification-report", responses=out.returns(out.VerificationReport))
def report(pid:UUID,subject:str=Depends(identity),offset:int=0):
    with session_factory()() as db:
        get_project(db,pid,subject,READ)
        tasks=list(db.scalars(select(Task).where(Task.project_id==pid).order_by(Task.number).offset(max(0,offset)).limit(101)))
        results=evaluate_many(db,[t.id for t in tasks[:100]])
        return {"tasks":[{"id":t.id,"title":t.title,"status":t.status,**results[t.id]} for t in tasks[:100]],"has_more":len(tasks)>100}

@router.post("/projects/{pid}/tasks/{tid}/criteria/{cid}/revision",status_code=201, responses=out.returns(out.CriterionRevision, 201))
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

@router.post("/projects/{pid}/tasks/{tid}/evidence/{eid}/revoke",status_code=201, responses=out.returns(out.RevokedOut, 201))
def revoke(pid:UUID,tid:UUID,eid:UUID,body:ReviewInput,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        t=db.scalar(select(Task).where(Task.id==tid,Task.project_id==pid))
        e=db.scalar(select(Evidence).join(Criterion).where(Evidence.id==eid,Criterion.task_id==tid,Criterion.active.is_(True)))
        if t is None or e is None: raise HTTPException(404,"Evidence not found")
        if p.status=="archived" or t.status=="cancelled": raise HTTPException(409,"Task unavailable")
        if body.decision!="rejected": raise HTTPException(403,"Independent rejection required")
        own=person(e.submitted_by)==person(subject)
        if own:
            if not viewer(db,p.workspace_id,subject)["solo"]: raise HTTPException(403,"Independent rejection required")
        from .agent_models import Lease
        lease=db.get(Lease,tid)
        if lease is not None:
            expiry=lease.expires_at
            if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
            if expiry>datetime.now(timezone.utc): raise HTTPException(409,"Release task lease first")
            db.delete(lease)
        r=Review(evidence_id=eid,reviewer=subject,decision="rejected",note=body.note,created_at=datetime.now(timezone.utc),self_review=own)
        db.add(r);db.flush()
        if t.status=="done" and not evaluate(db,tid)["passed"]:
            restart_verification(db, tid)
            t.status="verification"
            t.board_position=None
        return {"id":r.id,"task_status":t.status}

class AttestationInput(BaseModel):
    repository_id:UUID
    sha:str=Field(pattern=r"^[a-fA-F0-9]{40}$")
    kind:Literal["commit","ci"]

@router.post("/projects/{pid}/tasks/{tid}/criteria/{cid}/attest",status_code=201, responses=out.returns(out.AttestedOut, 201))
def attest_evidence(pid:UUID,tid:UUID,cid:UUID,body:AttestationInput,subject:str=Depends(identity)):
    import httpx
    from .repository_models import Repository,ProjectRepository
    from .repository_routes import provider_access
    from .attestation import attest, ci_requirements
    def linked(db):
        p,t=scope(db,pid,tid,subject,True)
        require_human(db,p.workspace_id,subject)
        require_membership(db,p.workspace_id,subject,{"owner","admin"})
        c=db.scalar(select(Criterion).where(Criterion.id==cid,Criterion.task_id==tid,Criterion.active.is_(True)))
        repo=db.scalar(select(Repository).join(ProjectRepository).where(Repository.id==body.repository_id,Repository.workspace_id==p.workspace_id,ProjectRepository.project_id==pid))
        if c is None or repo is None: raise HTTPException(404,"Criterion or linked repository not found")
        return repo.provider,repo.full_name,repo.instance
    with session_factory()() as db,db.begin():
        kind,name,instance=linked(db)
    # PB-2102: ask the provider without holding the project; then check again, because it may have changed meanwhile.
    provider=provider_access(subject,kind)
    if provider.base!=instance: raise HTTPException(409,"Provider instance mismatch")
    try:
        required=ci_requirements(kind,name) if body.kind=="ci" else ()
        verified=attest(provider,name,body.sha,body.kind,required)
    except (httpx.HTTPError,ValueError): raise HTTPException(502,"Provider attestation failed") from None
    if not verified: raise HTTPException(409,"Provider did not confirm evidence")
    with session_factory()() as db,db.begin():
        if linked(db)!=(kind,name,instance): raise HTTPException(409,"Repository changed during the check")
        e=Evidence(criterion_id=cid,kind=body.kind,reference=f"{kind}:{name}@{body.sha}",attestation={**verified,"provider":kind,"repository_id":str(body.repository_id),"verified_at":datetime.now(timezone.utc).isoformat()},submitted_by=subject,created_at=datetime.now(timezone.utc))
        db.add(e);db.flush()
        return {"id":e.id,"provider_verified":True,"review_required":True}

@router.get("/projects/{pid}/release-readiness", responses=out.returns(out.ReleaseReadiness))
def readiness(pid:UUID,subject:str=Depends(identity),details:bool=False):
    from .dashboard import blocked_condition
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        counts={"total":0,"done":0,"verified":0,"blocked":0,"required":0,"approved":0}
        rows=list(db.execute(select(Task.id, Task.status, blocked_condition().label("blocked"), Task.number, Task.title)
                             .where(Task.project_id==pid, Task.status!="cancelled").order_by(Task.number)))
        results=evaluate_many(db,[row.id for row in rows])
        tasks=[]
        for tid,status,blocker,number,title in rows:
            counts["total"]+=1
            counts["done"]+=int(status=="done")
            result = results[tid]
            required = [c for c in result["criteria"] if c["required"]]
            approved = sum(c["passed"] for c in required)
            held = bool(blocker) or not result["passed"]
            counts["required"] += len(required)
            counts["approved"] += approved
            counts["verified"] += int(bool(required) and result["passed"])
            counts["blocked"] += int(held)
            if details:
                tasks.append({"id": tid, "key": f"{p.key}-{number:04d}", "title": title, "status": status,
                              "blocked": held, "dependency": bool(blocker), "required": len(required), "approved": approved,
                              "missing": sum(not c["evidence"] for c in required)})
        ready = counts["total"] > 0 and counts["done"] == counts["total"] and counts["blocked"] == 0
        return {**counts, "ready": ready, **({"tasks": tasks} if details else {})}


class QueueItem(BaseModel):
    evidence_id:UUID
    task_id:UUID
    task_key:str
    task_title:str
    task_status:str
    criterion_id:UUID
    criterion:str
    required:bool
    kind:str
    reference:str
    provider_verified:bool
    submitted_by:str
    created_at:datetime
    can_review:bool


@router.get("/projects/{pid}/review-queue",response_model=list[QueueItem])
def review_queue(pid:UUID,subject:str=Depends(identity)):
    """PB-1301: evidence nobody has reviewed yet, oldest first, on open tasks. One query for the list."""
    from sqlalchemy import exists
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        me=viewer(db,p.workspace_id,subject)
        rows=db.execute(
            select(Evidence,Criterion,Task)
            .join(Criterion,Criterion.id==Evidence.criterion_id)
            .join(Task,Task.id==Criterion.task_id)
            .where(Task.project_id==pid,Criterion.active.is_(True),Task.status.not_in(["done","cancelled"]),~exists().where(Review.evidence_id==Evidence.id))
            .order_by(Evidence.created_at,Evidence.id)
            .limit(200))
        return [{"evidence_id":e.id,"task_id":t.id,"task_key":f"{p.key}-{t.number:04d}","task_title":t.title,"task_status":t.status,
                 "criterion_id":c.id,"criterion":c.description,"required":c.required,"kind":e.kind,"reference":e.reference,
                 "provider_verified":bool(e.attestation),"submitted_by":e.submitted_by,"created_at":e.created_at,
                 "can_review":me["can_review"] and (person(e.submitted_by)!=person(subject) or me["solo"])} for e,c,t in rows]
