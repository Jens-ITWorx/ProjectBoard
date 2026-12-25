import time,logging,signal
from threading import Event
import select as io_select
import socket
from datetime import datetime,timezone,timedelta
from sqlalchemy import text, Text, bindparam, cast, func, insert, literal, select
from sqlalchemy.orm import load_only
from .database import session_factory
from .worker_health import heartbeat_writer, report_overdue
from .integration_models import Integration,IntegrationEvent
from .core_models import Project
from .context_changes import ContextChange

log=logging.getLogger(__name__)

def publication(event_id, project_id, source, sqlite=False):
    # Read the locked row on the server. No payload round trip through Python.
    obj = func.json_object if sqlite else func.json_build_object
    payload = func.json(IntegrationEvent.payload) if sqlite else IntegrationEvent.payload
    # PostgreSQL's variadic JSON builder needs typed string parameters.
    record = obj(cast("id", Text), cast(str(event_id), Text), cast("source", Text), cast(source, Text),
                 cast("kind", Text), IntegrationEvent.kind, cast("payload", Text), payload)
    return insert(ContextChange.__table__).from_select(
        ["project_id", "entity", "operation", "record"],
        select(literal(project_id), literal("ecosystem_event"), literal("INSERT"), record)
        .where(IntegrationEvent.id == event_id)
    )


EVENT_CLAIM = (
    select(IntegrationEvent, Integration.project_id, Integration.source)
    .options(load_only(IntegrationEvent.id, IntegrationEvent.attempts, IntegrationEvent.state,
                       IntegrationEvent.error, raiseload=True))
    .join(Integration, Integration.id == IntegrationEvent.integration_id)
    .where(Integration.enabled.is_(True), IntegrationEvent.state.in_(["pending", "retry"]),
           IntegrationEvent.next_attempt <= bindparam("due_at"))
    .order_by(IntegrationEvent.next_attempt, IntegrationEvent.id)
    .limit(1).with_for_update(of=IntegrationEvent, skip_locked=True)
)


def process_one():
    return bool(process_batch(1))


def process_batch(limit=16):
    """Bound transaction duration and never acquire two project locks together."""
    now = datetime.now(timezone.utc)
    with session_factory()() as db, db.begin():
        rows = db.execute(EVENT_CLAIM.limit(limit), {"due_at": now}).all()
        prefix = []
        for row in rows:
            if row[1] != rows[0][1]:
                break  # preserve global queue order
            prefix.append(row)
        if len(prefix) > 1 and db.get_bind().dialect.name == "postgresql":
            if _deliver_group(db, prefix):
                return len(prefix)
        for row in prefix:
            _deliver(db, row, now)
        return len(prefix)


PUBLISH_GROUP = text("""
WITH requested AS (
    SELECT CAST(value AS uuid) AS id, pos
    FROM unnest(CAST(:ids AS text[])) WITH ORDINALITY AS u(value,pos)
), delivered AS (
    UPDATE ecosystem_event e SET state='processed', attempts=e.attempts+1, error=NULL
    FROM requested r WHERE e.id=r.id
    RETURNING e.id,e.integration_id,e.kind,e.payload,r.pos
)
INSERT INTO context_change(project_id,entity,operation,record)
SELECT i.project_id,'ecosystem_event','INSERT',
       json_build_object('id',d.id,'source',i.source,'kind',d.kind,'payload',d.payload)
FROM delivered d JOIN ecosystem_integration i ON i.id=d.integration_id
WHERE i.enabled AND i.project_id=CAST(:pid AS uuid)
ORDER BY d.pos
""")


def _deliver_group(db, rows):
    # All rows are already locked. Undo the whole attempt before falling
    # back to the per-event savepoint and retry logic on any mismatch.
    pid = rows[0][1]
    try:
        with db.begin_nested():
            lock = func.pg_advisory_xact_lock(func.hashtextextended(str(pid), 0))
            if db.execute(select(Project.id, lock).where(
                    Project.id == pid, Project.status != "archived")).first() is None:
                raise ValueError("Project unavailable")
            params = {"ids": [str(row[0].id) for row in rows], "pid": str(pid)}
            if db.execute(PUBLISH_GROUP, params).rowcount != len(rows):
                raise ValueError("Incomplete publication")
        return True
    except Exception:
        return False


# The savepoint rolls back both changes if the integration was disabled
# or moved between claim and publication. Only the ID crosses the wire.
PUBLISH_PG = text("""
WITH delivered AS (
    UPDATE ecosystem_event SET state='processed', attempts=attempts+1, error=NULL
    WHERE id=CAST(:eid AS uuid) RETURNING id, integration_id, kind, payload
)
INSERT INTO context_change(project_id,entity,operation,record)
SELECT i.project_id,'ecosystem_event','INSERT',
       json_build_object('id',d.id,'source',i.source,'kind',d.kind,'payload',d.payload)
FROM delivered d JOIN ecosystem_integration i ON i.id=d.integration_id
WHERE i.enabled AND i.project_id=CAST(:pid AS uuid)
""")


def _deliver(db, row, now):
    e, project_id, source = row
    # begin_nested flushes pending changes. Set attempts after the savepoint
    # so the attempt and final state reach PostgreSQL in a single UPDATE.
    attempts = e.attempts + 1
    try:
        with db.begin_nested():
            lock = func.pg_advisory_xact_lock(func.hashtextextended(str(project_id), 0))
            available = db.execute(select(Project.id, lock).where(
                Project.id == project_id, Project.status != "archived"
            )).first()
            if available is None:
                raise ValueError("Project unavailable")
            if db.get_bind().dialect.name == "postgresql":
                if db.execute(PUBLISH_PG, {"eid": str(e.id), "pid": str(project_id)}).rowcount != 1:
                    raise ValueError("Integration changed")
                return
            stmt = publication(e.id, project_id, source, db.get_bind().dialect.name == "sqlite")
            if db.execute(stmt).rowcount != 1:
                raise ValueError("Event unavailable")
        e.state = "processed"
        e.error = None
    except Exception:
        e.state = "failed" if attempts >= 5 else "retry"
        e.error = "Event processing failed"
        e.next_attempt = now + timedelta(seconds=min(3600, 30 * 2**attempts))
    e.attempts = attempts


class QueueWake:
    """One bounded, autocommit LISTEN session. Notifications are hints only."""
    def __init__(self, *, repository=False):
        self.repository = repository
        self.conn = None
        self.reader, self.writer = socket.socketpair()
        self.writer.setblocking(False)
        self.retry_after = 0.
        self.signaled = False

    def connect(self):
        if self.conn is not None or time.monotonic() < self.retry_after:
            return
        from .database import engine
        self.retry_after = time.monotonic() + 60
        if engine().dialect.name != "postgresql" or engine().dialect.driver != "psycopg":
            return
        try:
            self.conn = engine().connect().execution_options(isolation_level="AUTOCOMMIT")
            self.signaled = False
            self.conn.connection.driver_connection.add_notify_handler(self._notified)
            self.conn.exec_driver_sql("LISTEN pb_repository_ready" if self.repository else "LISTEN pb_events_ready")
        except Exception:
            self.disconnect()

    def _notified(self, _notice):
        self.signaled = True

    def disconnect(self):
        if self.conn is not None:
            conn, self.conn = self.conn, None
            # Never return a subscribed PostgreSQL session to the pool.
            conn.invalidate()
            conn.close()

    def wait(self, stop, deadline):
        if stop.is_set():
            return
        if self.conn is None:
            stop.wait(10 if self.repository else 5)
            return
        try:
            driver = self.conn.connection.driver_connection
            if self.repository:
                # The durable claims remain authoritative. Drain only on
                # readability, so idle cycles do not add a SELECT.
                ready, _, _ = io_select.select([driver, self.reader], [], [], 10.)
                if driver in ready:
                    self.conn.exec_driver_sql("SELECT 1")
                    self.signaled = False
                return
            # Respect scheduled retries even if no notification is generated.
            due = self.conn.exec_driver_sql(
                "SELECT EXTRACT(epoch FROM min(e.next_attempt)-now()) FROM ecosystem_event e "
                "JOIN ecosystem_integration i ON i.id=e.integration_id "
                "WHERE i.enabled AND e.state IN ('pending','retry')").scalar()
            delay = min(30., max(0., deadline - time.monotonic()))
            if due is not None:
                delay = min(delay, float(due) if due > 0 else 5.)
            if self.signaled:
                self.signaled = False
                return
            # Readable socket wakes the durable claim. The following
            # deadline query drains notifications through the handler.
            io_select.select([driver, self.reader], [], [], delay)
        except Exception:
            self.disconnect()
            stop.wait(10 if self.repository else 5)

    def close(self):
        self.disconnect()
        self.reader.close()
        self.writer.close()


def main():
    from .database import worker_process
    worker_process()
    logging.basicConfig(level=logging.INFO)
    from functools import partial
    from .integration_sync import OverdueReport, synchronize_all
    from .recurring_worker import process_one as run_recurring
    from .retention import prune
    pulse = heartbeat_writer("integration")
    report = OverdueReport(partial(report_overdue, "integration"))
    poll = partial(synchronize_all, page_cache={}, pulse=pulse)

    def synchronize(stop):
        poll(stop)
        if not stop.is_set():
            report()

    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    wake = QueueWake()
    previous = signal.set_wakeup_fd(wake.writer.fileno())
    try:
        run_loop(stop, wake, pulse, synchronize, run_recurring, partial(prune, pulse=pulse))
    finally:
        signal.set_wakeup_fd(previous)
        wake.close()


def run_maintenance(maintenance, stop):
    """Seconds until the next retention pass. A failure here never holds up event delivery."""
    try:
        return 60 if maintenance(stop) else 3600
    except Exception as exc:
        log.warning("Retention failed (%s)", type(exc).__name__)
        return 3600


def run_loop(stop, wake, pulse, synchronize_all, run_recurring, maintenance=None):
    batch = 16
    next_maintenance = 0.
    last_sync = -300
    last_recurrence = -60
    while not stop.is_set():
        try:
            if time.monotonic() - last_sync >= 300:
                synchronize_all(stop)
                last_sync = time.monotonic()
            if stop.is_set():
                break
            wake.connect()
            worked = process_batch(batch)
            # Back off speculative locks when a project prefix is short.
            batch = 16 if not worked else min(16, 2 * worked)
            if time.monotonic() - last_recurrence >= 60:
                for _ in range(10):
                    if stop.is_set() or not run_recurring():
                        break
                last_recurrence = time.monotonic()
            if maintenance is not None and not worked and time.monotonic() >= next_maintenance:
                next_maintenance = time.monotonic() + run_maintenance(maintenance, stop)
            pulse()
            if not worked:
                wake.wait(stop, min(last_sync + 300, last_recurrence + 60))
        except Exception:
            log.error("Integration worker unavailable")
            stop.wait(10)


if __name__ == "__main__":
    main()
