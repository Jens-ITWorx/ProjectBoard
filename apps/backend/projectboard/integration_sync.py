from datetime import datetime,timezone,timedelta
from collections import Counter
from itertools import batched
from contextlib import contextmanager
import logging
import os
import re
from uuid import UUID, uuid4
from sqlalchemy import JSON, cast, func, literal, select, text
from sqlalchemy.dialects.postgresql import insert
from .database import session_factory
from .core_models import Project
from .integration_models import Integration,IntegrationEvent,SyncRun,stale_after
from .native_adapters import fetch, PackedPoll

def _record(db, iid, started, state, accepted):
    db.add(SyncRun(integration_id=iid, started_at=started, finished_at=datetime.now(timezone.utc),
                   state=state, accepted=accepted))


def event_insert(group, iid, now, postgres):
    values = []
    for external_id, kind, encoded in group:
        # Force a text bind to avoid JSON-encoding an already encoded value.
        # PostgreSQL requires an explicit JSON cast. SQLite stores JSON as text.
        payload = literal(encoded.decode("utf-8"))
        values.append(dict(id=uuid4(), integration_id=iid, external_id=external_id,
                           kind=kind, payload=cast(payload, JSON) if postgres else payload,
                           state="pending", attempts=0, received_at=now, next_attempt=now))
    return insert(IntegrationEvent.__table__).values(values).on_conflict_do_nothing(
        index_elements=["integration_id", "external_id"]
    )


def _synchronize(iid, started, factory, page_cache=None):
    with factory() as db, db.begin():
        integration = db.get(Integration, iid)
        if integration is None:
            return {"accepted": 0}
        if not integration.enabled:
            _record(db, iid, started, "success", 0)
            return {"accepted": 0}
        source = integration.source

    options = {"page_cache": page_cache} if page_cache is not None and source == "projectbrain" else {}
    events = fetch(source, iid, packed=True, **options)
    try:
        return _publish(factory, iid, source, started, events)
    finally:
        if isinstance(events, PackedPoll):
            events.close()


# Decode each bounded UTF-8 block server-side. The driver never needs a
# wide Unicode copy of a complete batch. Ordinality preserves first-wins.
PACKED_INSERT = text("""
INSERT INTO ecosystem_event(id,integration_id,external_id,kind,payload,state,attempts,received_at,next_attempt)
SELECT gen_random_uuid(), CAST(:iid AS uuid), v->>'external_id', v->>'kind', v,
       'pending', 0, :stamp, :stamp
FROM json_array_elements(CAST('[' || convert_from(CAST(:body AS bytea), 'UTF8') || ']' AS json))
     WITH ORDINALITY AS items(v, pos)
ORDER BY pos
ON CONFLICT(integration_id,external_id) DO NOTHING
""")


def insert_groups(db, events, iid, now):
    postgres = db.get_bind().dialect.name == "postgresql"
    if postgres and isinstance(events, PackedPoll):
        for size, data in events.chunks():
            yield size, db.execute(PACKED_INSERT, {"iid": str(iid), "stamp": now, "body": data}).rowcount
    else:
        for group in batched(events, 100):
            yield len(group), db.execute(event_insert(group, iid, now, postgres)).rowcount


def _publish(factory, iid, source, started, events):
    now = datetime.now(timezone.utc)
    with factory() as db, db.begin():
        integration = db.scalar(select(Integration).where(Integration.id == iid).with_for_update())
        if integration is None:
            return {"accepted": 0}
        if not integration.enabled or integration.source != source:
            _record(db, iid, started, "success", 0)
            return {"accepted": 0}
        count = 0
        # Keep the integration lock and one transaction across every chunk.
        for size, inserted in insert_groups(db, events, iid, now):
            if not 0 <= inserted <= size:
                raise RuntimeError("Event publication count unavailable")
            count += inserted
        _record(db, iid, started, "success", count)
        return {"accepted": count}


class PollBusy(Exception):
    """A poll already owns this integration."""


@contextmanager
def poll_owner(factory, iid):
    engine = factory.kw["bind"]
    if engine.dialect.name != "postgresql":
        yield factory
        return
    # Session-level lock. No transaction or row lock spans provider HTTP.
    key = {"owner": "ProjectBoard/poll/" + iid.hex}
    from sqlalchemy.orm import sessionmaker
    with engine.connect() as conn:
        try:
            acquired = conn.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:owner,0))"), key)
            conn.commit()
        except BaseException:
            conn.invalidate()
            raise
        if not acquired:
            raise PollBusy()
        try:
            yield sessionmaker(bind=conn)
        finally:
            try:
                if conn.invalidated or not conn.scalar(
                        text("SELECT pg_advisory_unlock(hashtextextended(:owner,0))"), key):
                    raise RuntimeError("Integration lock lost")
            except BaseException:
                conn.invalidate()
                raise


def synchronize(iid, *, scheduled=False, page_cache=None):
    started = datetime.now(timezone.utc)
    try:
        with poll_owner(session_factory(), iid) as factory:
            if scheduled:
                with factory() as db:
                    recent = db.scalar(select(SyncRun.id).where(
                        SyncRun.integration_id == iid, SyncRun.state == "success",
                        SyncRun.started_at >= started - timedelta(seconds=16)).limit(1))
                    if recent is not None:
                        return {"accepted": 0}
            return _synchronize(iid, started, factory, page_cache if scheduled else None)
    except PollBusy:
        raise
    except Exception:
        # Failure history must survive the rolled-back publication transaction.
        with session_factory()() as db, db.begin():
            if db.get(Integration, iid) is not None:
                _record(db, iid, started, "failed", 0)
        raise


def synchronize_all(stop=None, *, page_cache=None, pulse=lambda: None):
    configured = [
        UUID(hex=match[1]) for key, value in os.environ.items()
        if value and (match := re.fullmatch(r"PROJECTBOARD_INTEGRATION_([A-F0-9]{32})_URL", key))
    ]
    if not configured:
        return
    with session_factory()() as db:
        ids = list(db.scalars(select(Integration.id).where(
            Integration.enabled.is_(True), Integration.id.in_(configured))))
    for iid in ids:
        if stop is not None and stop.is_set():
            break
        pulse()
        try:
            synchronize(iid, scheduled=True, page_cache=page_cache)
        except PollBusy:
            continue
        except Exception:
            logging.warning("Integration synchronization failed: %s", iid)


def overdue_integrations(now=None):
    """Enabled integrations that used to run but have had no run for too long, whoever is responsible for polling
    them. Missing configuration shows up here, because the worker then skips them without an error."""
    now = now or datetime.now(timezone.utc)
    latest = func.max(SyncRun.started_at)
    with session_factory()() as db:
        return [tuple(row) for row in db.execute(
            select(Integration.id, Integration.source)
            .join(SyncRun, SyncRun.integration_id == Integration.id)
            .join(Project, Project.id == Integration.project_id)
            .where(Integration.enabled.is_(True), Project.status != "archived")
            .group_by(Integration.id, Integration.source).having(latest < now - stale_after())
            .order_by(Integration.source, Integration.id))]


class OverdueReport:
    """Tell the health check and the log about overdue integrations; repeat an unchanged log line once an hour."""

    def __init__(self, publish):
        self.publish = publish
        self.logged = None

    def __call__(self, now=None):
        now = now or datetime.now(timezone.utc)
        rows = overdue_integrations(now)
        self.publish(len(rows))
        found = frozenset(iid for iid, _ in rows)
        if not rows:
            if self.logged and self.logged[0]:
                logging.info("All enabled integrations have a recent run again")
            self.logged = (found, now)
            return rows
        if self.logged is None or self.logged[0] != found or now - self.logged[1] >= timedelta(hours=1):
            counts = Counter(source for _, source in rows)
            logging.error("%d enabled integrations have had no run since %s (%s). Check their configuration or disable them.",
                          len(rows), (now - stale_after()).isoformat(timespec="minutes"),
                          ", ".join(f"{source}: {count}" for source, count in sorted(counts.items())))
            self.logged = (found, now)
        return rows
