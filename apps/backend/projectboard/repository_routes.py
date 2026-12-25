from uuid import UUID
import os
import httpx
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import or_, select
from . import responses as out
from .auth import identity
from .database import session_factory
from .workspaces import require_membership, require_human
from .core import get_project,READ
from .models import Workspace
from .repository_models import Repository,ProjectRepository
from .git_provider import GiteaProvider
from .github_provider import GitHubProvider
from typing import Literal

router=APIRouter(prefix="/api/v1")
MANAGERS={"owner","admin"}

def provider_access(subject,kind='gitea'):
    # Global credential is deliberately restricted to explicitly configured operators.
    if subject not in {s.strip() for s in os.getenv("GITEA_OPERATOR_SUBJECTS","").split(",") if s.strip()}:
        raise HTTPException(403,"Provider access denied")
    try:
        return GitHubProvider() if kind=='github' else GiteaProvider()
    except (KeyError,ValueError):
        raise HTTPException(503,"Provider not configured") from None

def data(r):
    return {"id":r.id,"provider":r.provider,"full_name":r.full_name,"default_branch":r.default_branch,"private":r.private,
            "synced_at":r.synced_at,"last_error":r.last_error,"last_error_status":r.last_error_status,
            "sync_failures":r.sync_failures,"next_sync_at":r.sync_after}

@router.get("/workspaces/{wid}/repositories", responses=out.returns(list[out.RepositoryOut]))
def repositories(wid:UUID,subject:str=Depends(identity),offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=100)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [data(r) for r in db.scalars(select(Repository).where(Repository.workspace_id==wid).order_by(Repository.id).offset(offset).limit(limit))]

@router.post("/workspaces/{wid}/repositories/sync", responses=out.returns(out.RepositorySync))
def sync(wid:UUID,subject:str=Depends(identity),page:int=Query(1,ge=1,le=1000),kind:Literal['gitea','github']='gitea'):
    with session_factory()() as db:
        require_membership(db,wid,subject,{"owner","admin"})
        require_human(db,wid,subject)
    provider=provider_access(subject,kind)
    try:
        rows=provider.repositories(page=page)
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        raise HTTPException(502,"Provider request failed") from None
    with session_factory()() as db,db.begin():
        require_membership(db,wid,subject,{"owner","admin"})
        require_human(db,wid,subject)
        db.scalar(select(Workspace).where(Workspace.id==wid).with_for_update())
        for row in rows:
            r=db.scalar(select(Repository).where(Repository.workspace_id==wid,Repository.provider==kind,Repository.instance==provider.base,Repository.external_id==row["external_id"]))
            if r is None:
                r=Repository(workspace_id=wid,provider=kind,instance=provider.base,external_id=row["external_id"])
                db.add(r)
            for k in ("full_name","default_branch","private"):
                setattr(r,k,row[k])
            if r.sync_failures:
                # The provider lists it again for this token, so do not wait out the backoff.
                r.sync_failures,r.sync_after=0,None
        return {"processed":len(rows),"next_page":page+1 if len(rows)==50 else None}

@router.get("/projects/{pid}/repositories", responses=out.returns(list[out.RepositoryOut]))
def linked(pid:UUID,subject:str=Depends(identity),offset:int=Query(0,ge=0),limit:int=Query(500,ge=1,le=500)):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        query = (select(Repository).join(ProjectRepository)
                 .where(ProjectRepository.project_id==pid, Repository.workspace_id==p.workspace_id)
                 .order_by(Repository.id).offset(offset).limit(limit))
        return [data(r) for r in db.scalars(query)]

@router.put("/projects/{pid}/repositories/{rid}", responses=out.returns(out.RepositoryOut))
def link(pid:UUID,rid:UUID,subject:str=Depends(identity)):
    """Linking lets agents read the repository with the administrator's token, so only owners and admins decide that."""
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,MANAGERS,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        r=db.scalar(select(Repository).where(Repository.id==rid,Repository.workspace_id==p.workspace_id))
        if r is None: raise HTTPException(404,"Repository not found")
        if db.get(ProjectRepository,(pid,rid)) is None:
            db.add(ProjectRepository(project_id=pid,repository_id=rid))
        return data(r)

@router.delete("/projects/{pid}/repositories/{rid}",status_code=204)
def unlink(pid:UUID,rid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,MANAGERS,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        row=db.get(ProjectRepository,(pid,rid))
        if row: db.delete(row)
        from .issue_models import IssueSync
        sync=db.get(IssueSync,pid)
        if sync is not None and sync.repository_id==rid: db.delete(sync)

@router.get("/projects/{pid}/repositories/{rid}/commits", responses=out.returns(list[out.CommitOut]))
def commits(pid:UUID,rid:UUID,subject:str=Depends(identity),q:str=Query("",max_length=100),limit:int=Query(30,ge=1,le=100)):
    """PB-1301: commits the repository sync stored for a linked repository, to pick a SHA instead of pasting one.
    The sync keeps no commit dates, so this is a search over known commits, not a recency list."""
    from .activity_models import RepositoryActivity
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        if db.scalar(select(Repository.id).join(ProjectRepository).where(Repository.id==rid,Repository.workspace_id==p.workspace_id,ProjectRepository.project_id==pid)) is None:
            raise HTTPException(404,"Linked repository not found")
        query=select(RepositoryActivity.external_id,RepositoryActivity.title).where(RepositoryActivity.repository_id==rid,RepositoryActivity.kind=="commits")
        text=q.strip()
        if text:
            escaped=text.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")
            query=query.where(or_(RepositoryActivity.external_id.ilike(escaped+"%",escape="\\"),RepositoryActivity.title.ilike("%"+escaped+"%",escape="\\")))
        return [{"sha":sha,"message":title.split("\n",1)[0]} for sha,title in db.execute(query.order_by(RepositoryActivity.title,RepositoryActivity.external_id).limit(limit))]

@router.get("/projects/{pid}/repository-activity", responses=out.returns(list[out.RepositoryActivityOut]))
def activity(pid:UUID,subject:str=Depends(identity),limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
    import re
    from .activity_models import RepositoryActivity
    from .core_models import Task
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        tasks={f"{p.key}-{t.number:04d}":str(t.id) for t in db.scalars(select(Task).where(Task.project_id==pid))}
        rows=db.scalars(select(RepositoryActivity).join(ProjectRepository,ProjectRepository.repository_id==RepositoryActivity.repository_id).join(Repository,Repository.id==RepositoryActivity.repository_id).where(ProjectRepository.project_id==pid,Repository.workspace_id==p.workspace_id).order_by(RepositoryActivity.repository_id,RepositoryActivity.kind,RepositoryActivity.external_id).offset(offset).limit(limit))
        return [{"repository_id":r.repository_id,"kind":r.kind,"external_id":r.external_id,"title":r.title,"state":r.state,"task_ids":[tasks[k] for k in sorted(set(re.findall(r"\b"+re.escape(p.key)+r"-[0-9]{4,}\b",r.title))) if k in tasks]} for r in rows]
