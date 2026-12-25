from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_, select
from . import responses as out
from .agent_models import Agent
from .auth import execution_worker, hermes, identity, is_delegated
from .database import session_factory
from .models import Membership, Workspace

router = APIRouter(prefix="/api/v1")

@router.get("/me", responses=out.returns(out.Me))
def me(subject: str = Depends(identity)):
    return {"subject": subject}

@router.get("/workspaces", responses=out.returns(list[out.WorkspaceOut]))
def workspaces(subject: str = Depends(identity), offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=500)):
    with session_factory()() as db:
        query = (select(Workspace.id, Workspace.name, Membership.role)
                 .join(Membership, Membership.workspace_id == Workspace.id)
                 .outerjoin(Agent, (Agent.workspace_id == Workspace.id) & (Agent.subject == Membership.subject))
                 .where(Membership.subject == subject,
                        Agent.permission != "disabled" if is_delegated(subject) else or_(Agent.id.is_(None), Agent.permission != "disabled"))
                 .order_by(Workspace.id).offset(offset).limit(limit))
        rows = db.execute(query)
        return [{"id": str(row.id), "name": row.name, "role": row.role} for row in rows]

def access(db, workspace_id, subject):
    """Membership and agent registration of a subject in one query, remembered for the rest of the request's session.
    PB-1203: require_membership, require_human and enforce_lease used to query these separately."""
    cache = db.info.setdefault("access", {})
    key = (str(workspace_id), subject)
    if key not in cache:
        row = db.execute(
            select(Membership, Agent)
            .outerjoin(Agent, and_(Agent.workspace_id == Membership.workspace_id, Agent.subject == Membership.subject))
            .where(Membership.workspace_id == workspace_id, Membership.subject == subject)
        ).first()
        if row is None:  # not a member; an agent row without membership grants nothing, but keep it visible to callers
            cache[key] = (None, db.scalar(select(Agent).where(Agent.workspace_id == workspace_id, Agent.subject == subject)))
        else:
            cache[key] = (row[0], row[1])
    return cache[key]

def agent_of(db, workspace_id, subject):
    return access(db, workspace_id, subject)[1]

def workspace_access(db, workspace_id: UUID, subject: str, roles: set[str]):
    member, agent = access(db, workspace_id, subject)
    if member is None or member.role not in roles:
        raise HTTPException(403, "Workspace access denied")
    if agent is not None and agent.permission == "disabled":
        raise HTTPException(403, "Agent is disabled")
    if (hermes(subject) or execution_worker(subject)) and (agent is None or not agent.project_ids):
        raise HTTPException(403, "Explicit Hermes project grants required" if hermes(subject) else "Explicit executor project grants required")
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
    if agent_of(db,workspace_id,subject) is not None:
        raise HTTPException(403,"Agent cannot perform administrative or unleased operations")


@router.post("/me/profile", responses=out.returns(out.ProfileOut))
def profile(subject: str = Depends(identity)):
    """PB-1302: store the caller's readable name from their own verified token (never from the request body) on
    their memberships, so activity can say who did something. Returns the stored name."""
    from . import request_context
    from sqlalchemy import update
    name = request_context.current().get("name")
    if name:
        with session_factory()() as db, db.begin():
            db.execute(update(Membership).where(Membership.subject == subject, Membership.display_name.is_distinct_from(name)).values(display_name=name))
    return {"subject": subject, "display_name": name}
