"""PB-2104: optional retention for machine-written history, in small batches.

Both settings are off by default: nothing is deleted until an operator sets a number of days.
- PROJECTBOARD_CONTEXT_RETENTION_DAYS: journal copies of repository activity and provider events. The rows they were
  copied from stay in repository_activity and ecosystem_event. History written by people (tasks, comments, plans,
  evidence) is never removed.
- PROJECTBOARD_SYNC_RUN_RETENTION_DAYS: finished integration runs. The newest run per integration and result stays,
  because integration health is read from it.
"""
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import aliased

from .context_changes import ContextChange
from .database import session_factory
from .integration_models import SyncRun
from .ux_models import NotificationRead

log = logging.getLogger(__name__)
MACHINE_ENTITIES = ("repository_activity", "ecosystem_event")
BATCH = 5000
MAX_BATCHES = 20
CONTEXT_DAYS = "PROJECTBOARD_CONTEXT_RETENTION_DAYS"
SYNC_RUN_DAYS = "PROJECTBOARD_SYNC_RUN_RETENTION_DAYS"


def retention_days(name):
    """Days to keep, or None for 'keep everything'. A value that is not a whole number of days also deletes nothing."""
    raw = os.getenv(name, "").strip()
    if raw in {"", "0"}:
        return None
    if not raw.isascii() or not raw.isdigit() or len(raw) > 5:
        log.error("%s is not a number of days; nothing is deleted", name)
        return None
    return int(raw)


def prune_context(db, cutoff, batch=BATCH):
    """Delete one batch of journal copies recorded before `cutoff`. The newest entry of each project stays, because
    reports read a project's last activity from it."""
    newest = aliased(ContextChange)
    last = (select(func.max(newest.seq)).where(newest.project_id == ContextChange.project_id)
            .correlate(ContextChange).scalar_subquery())
    old = (ContextChange.entity.in_(MACHINE_ENTITIES), ContextChange.recorded_at < cutoff)
    rows = list(db.scalars(select(ContextChange.seq).where(*old, ContextChange.seq < last)
                           .order_by(ContextChange.seq).limit(batch)))
    if not rows:
        return 0
    # Read markers point at journal rows; they mean nothing once the row is gone.
    db.execute(delete(NotificationRead).where(NotificationRead.seq.in_(rows)).execution_options(synchronize_session=False))
    db.execute(delete(ContextChange).where(ContextChange.seq.in_(rows)).execution_options(synchronize_session=False))
    return len(rows)


def prune_sync_runs(db, cutoff, batch=BATCH):
    newer = aliased(SyncRun)
    superseded = (select(newer.id).where(newer.integration_id == SyncRun.integration_id, newer.state == SyncRun.state,
                                         newer.started_at > SyncRun.started_at).correlate(SyncRun).exists())
    rows = list(db.scalars(select(SyncRun.id).where(SyncRun.started_at < cutoff, superseded).limit(batch)))
    if rows:
        db.execute(delete(SyncRun).where(SyncRun.id.in_(rows)).execution_options(synchronize_session=False))
    return len(rows)


def prune(stop=None, *, now=None, pulse=lambda: None, batch=BATCH, max_batches=MAX_BATCHES):
    """One bounded pass, each batch in its own transaction. Returns whether more work is waiting."""
    now = now or datetime.now(timezone.utc)
    waiting = False
    for name, step in ((CONTEXT_DAYS, prune_context), (SYNC_RUN_DAYS, prune_sync_runs)):
        days = retention_days(name)
        if days is None:
            continue
        removed = count = 0
        for _ in range(max_batches):
            if stop is not None and stop.is_set():
                break
            with session_factory()() as db, db.begin():
                count = step(db, now - timedelta(days=days), batch)
            removed += count
            pulse()
            if count < batch:
                break
        waiting = waiting or count == batch
        if removed:
            log.info("Retention removed %d rows (%s=%d)", removed, name, days)
    return waiting
