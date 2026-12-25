"""PB-2102: a worker lane that stands still.

The Engineering Dashboard decides whether a lane runs; ProjectBoard stores that decision and enforces it, so a worker
that did not read the dashboard's file (or read it too long ago) still cannot start or continue paid work. There is no
policy here: without a stored decision nothing is paused.
"""
from fastapi import HTTPException
from sqlalchemy import select

from .execution_models import WorkerLane

LANES = ("standard", "complex")
COMPLEX_PRIORITIES = ("critical", "high")


def lane_of(priority):
    return "complex" if priority in COMPLEX_PRIORITIES else "standard"


def paused_lanes(db, workspace_id):
    return sorted(db.scalars(select(WorkerLane.lane).where(WorkerLane.workspace_id == workspace_id,
                                                           WorkerLane.paused.is_(True))))


def pause_reason(db, workspace_id, lane):
    """Why this lane stands still, or None while it runs."""
    row = db.get(WorkerLane, (workspace_id, lane))
    if row is None or not row.paused:
        return None
    return f"The {lane} lane is paused" + (f": {row.reason}" if row.reason else "")


def require_running(db, workspace_id, lane):
    reason = pause_reason(db, workspace_id, lane)
    if reason is not None:
        raise HTTPException(409, reason)
