from uuid import UUID
import os
import httpx
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import select
from .auth import identity
from .database import session_factory
from .workspaces import require_membership, require_human
from .core import get_project,READ,WRITE
from .models import Workspace
from .repository_models import Repository,ProjectRepository
from .git_provider import GiteaProvider
from .github_provider import GitHubProvider
from typing import Literal

router=APIRouter(prefix="/api/v1")

def provider_access(subject,kind='gitea'):
    # Global credential is deliberately restricted to explicitly configured operators.
    if subject not in {s.strip() for s in os.getenv("GITEA_OPERATOR_SUBJECTS","").split(",") if s.strip()}:
        raise HTTPException(403,"Provider access denied")
    try:
        return GitHubProvider() if kind=='github' else GiteaProvider()
    except (KeyError,ValueError):
        raise HTTPException(503,"Provider not configured") from None

def data(r):
    return {"id":r.id,"provider":r.provider,"full_name":r.full_name,"default_branch":r.default_branch,"private":r.private}

@router.get("/workspaces/{wid}/repositories")
def repositories(wid:UUID,subject:str=Depends(identity),offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=100)):
    with session_factory()() as db:
        require_membership(db,wid,subject,READ)
        return [data(r) for r in db.scalars(select(Repository).where(Repository.workspace_id==wid).order_by(Repository.id).offset(offset).limit(limit))]

@router.post("/workspaces/{wid}/repositories/sync")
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
        return {"processed":len(rows),"next_page":page+1 if len(rows)==50 else None}

@router.get("/projects/{pid}/repositories")
def linked(pid:UUID,subject:str=Depends(identity),offset:int=Query(0,ge=0),limit:int|None=Query(None,ge=1,le=100)):
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        query = (select(Repository).join(ProjectRepository)
                 .where(ProjectRepository.project_id==pid, Repository.workspace_id==p.workspace_id)
                 .order_by(Repository.id).offset(offset))
        if limit is not None:
            query = query.limit(limit)
        return [data(r) for r in db.scalars(query)]

@router.put("/projects/{pid}/repositories/{rid}")
def link(pid:UUID,rid:UUID,subject:str=Depends(identity)):
    with session_factory()() as db,db.begin():
        p=get_project(db,pid,subject,WRITE,True)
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
        p=get_project(db,pid,subject,WRITE,True)
        require_human(db,p.workspace_id,subject)
        if p.status=="archived": raise HTTPException(409,"Project archived")
        row=db.get(ProjectRepository,(pid,rid))
        if row: db.delete(row)
        from .issue_models import IssueSync
        sync=db.get(IssueSync,pid)
        if sync is not None and sync.repository_id==rid: db.delete(sync)

@router.get("/projects/{pid}/repository-activity")
def activity(pid:UUID,subject:str=Depends(identity),limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
    import re
    from .activity_models import RepositoryActivity
    from .core_models import Task
    with session_factory()() as db:
        p=get_project(db,pid,subject,READ)
        tasks={f"{p.key}-{t.number:04d}":str(t.id) for t in db.scalars(select(Task).where(Task.project_id==pid))}
        rows=db.scalars(select(RepositoryActivity).join(ProjectRepository,ProjectRepository.repository_id==RepositoryActivity.repository_id).join(Repository,Repository.id==RepositoryActivity.repository_id).where(ProjectRepository.project_id==pid,Repository.workspace_id==p.workspace_id).order_by(RepositoryActivity.repository_id,RepositoryActivity.kind,RepositoryActivity.external_id).offset(offset).limit(limit))
        return [{"repository_id":r.repository_id,"kind":r.kind,"external_id":r.external_id,"title":r.title,"state":r.state,"task_ids":[tasks[k] for k in sorted(set(re.findall(r"\b"+re.escape(p.key)+r"-[0-9]{4,}\b",r.title))) if k in tasks]} for r in rows]
