from datetime import datetime,timedelta,timezone
from fastapi import HTTPException
from sqlalchemy import select
from .agent_models import Agent,Lease

# PB-2102: working on a card keeps it: every valid call leaves the worker at least this long.
RENEWAL=timedelta(seconds=300)

def enforce_lease(db,project,task_id,subject,token,*,agent_required=False):
    from .workspaces import agent_of
    agent=agent_of(db,project.workspace_id,subject)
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
        from .auth import hermes
        if hermes(subject):
            from .agent_routes import snapshot_matches
            from .core_models import Task
            task = db.get(Task, task_id)
            if task is None or not snapshot_matches(db, task, lease.claim_snapshot):
                # This may be a read-only transaction. Do not delete the lease here;
                # the regular heartbeat/claim path releases it and records the changed event.
                raise HTTPException(409, "Task context changed; call heartbeat to release the stale claim")
            from .execution_lanes import lane_of, pause_reason
            # In a paused lane only heartbeat answers, and it releases the card. A read-only caller does not commit this.
            if expiry < now+RENEWAL and pause_reason(db, project.workspace_id, lane_of(task.priority)) is None:
                lease.expires_at = now+RENEWAL
