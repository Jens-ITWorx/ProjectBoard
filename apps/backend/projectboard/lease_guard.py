from datetime import datetime,timezone
from fastapi import HTTPException
from sqlalchemy import select
from .agent_models import Agent,Lease

def enforce_lease(db,project,task_id,subject,token,*,agent_required=False):
    agent=db.scalar(select(Agent).where(Agent.workspace_id==project.workspace_id,Agent.subject==subject))
    lease=db.get(Lease,task_id)
    now=datetime.now(timezone.utc)
    expiry=lease.expires_at if lease else now
    if expiry.tzinfo is None: expiry=expiry.replace(tzinfo=timezone.utc)
    active=lease is not None and expiry>now
    if (agent_required and agent is None) or (agent is not None and agent.permission!="claim"):
        raise HTTPException(403,"Agent write permission denied")
    if agent is not None or active:
        if not active or agent is None or lease.agent_id!=agent.id or str(lease.token)!=token:
            raise HTTPException(409,"Valid task lease required")
