from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from .agent_models import Agent
from .auth import identity, is_delegated
from .database import session_factory
from .models import Membership, Workspace

router = APIRouter(prefix="/api/v1")

@router.get("/me")
def me(subject: str = Depends(identity)):
    return {"subject": subject}

@router.get("/workspaces")
def workspaces(subject: str = Depends(identity), offset: int = Query(0, ge=0), limit: int | None = Query(None, ge=1, le=100)):
    with session_factory()() as db:
        query = (select(Workspace.id, Workspace.name, Membership.role)
                 .join(Membership, Membership.workspace_id == Workspace.id)
                 .outerjoin(Agent, (Agent.workspace_id == Workspace.id) & (Agent.subject == Membership.subject))
                 .where(Membership.subject == subject,
                        Agent.permission != "disabled" if is_delegated(subject) else or_(Agent.id.is_(None), Agent.permission != "disabled"))
                 .order_by(Workspace.id).offset(offset))
        if limit is not None:
            query = query.limit(limit)
        rows = db.execute(query)
        return [{"id": str(row.id), "name": row.name, "role": row.role} for row in rows]

def workspace_access(db, workspace_id: UUID, subject: str, roles: set[str]):
    member = db.scalar(select(Membership).where(Membership.workspace_id == workspace_id, Membership.subject == subject))
    if member is None or member.role not in roles:
        raise HTTPException(403, "Workspace access denied")
    agent = db.scalar(select(Agent).where(Agent.workspace_id == workspace_id, Agent.subject == subject))
    if agent is not None and agent.permission == "disabled":
        raise HTTPException(403, "Agent is disabled")
    if agent is None and is_delegated(subject):
        # A delegated client identity only ever acts through an explicit agent grant.
        raise HTTPException(403, "Delegated client requires an agent grant")
    return member, agent


def require_membership(db, workspace_id: UUID, subject: str, roles: set[str], *, project_id: UUID | None = None):
    member, agent = workspace_access(db, workspace_id, subject, roles)
    if agent is not None and agent.project_ids is not None and str(project_id) not in agent.project_ids:
        raise HTTPException(403, "Agent requires an explicit project grant")
    return member

def require_human(db,workspace_id,subject):
    if db.scalar(select(Agent.id).where(Agent.workspace_id==workspace_id,Agent.subject==subject)) is not None:
        raise HTTPException(403,"Agent cannot perform administrative or unleased operations")
