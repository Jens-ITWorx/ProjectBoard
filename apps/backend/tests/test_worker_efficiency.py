"""Worker contracts with synthetic events and a private in-memory database."""
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from projectboard import integration_sync, worker_health
from projectboard.integration_models import Integration, IntegrationEvent, SyncRun
from projectboard.integration_routes import EventInput
from projectboard.reconcile import compact_page


def test_bulk_delivery_and_late_failure(monkeypatch):
    engine = create_engine("sqlite://")
    factory = sessionmaker(engine)
    for table in (Integration, IntegrationEvent, SyncRun):
        table.__table__.create(engine)
    iid = uuid4()
    with factory.begin() as db:
        db.add(Integration(id=iid, project_id=uuid4(), source="projectbrain"))
    monkeypatch.setattr(integration_sync, "session_factory", lambda: factory)
    events = [EventInput(external_id=str(i), kind="evidence", title="first") for i in range(100)]
    events.append(EventInput(external_id="0", kind="evidence", title="duplicate"))
    def packed_events(*args, packed):
        assert packed
        return [(e.external_id, e.kind, e.model_dump_json().encode()) if isinstance(e, EventInput)
                else e for e in events]

    monkeypatch.setattr(integration_sync, "fetch", packed_events)
    writes = []

    @event.listens_for(engine, "before_cursor_execute")
    def count_writes(conn, cursor, statement, params, context, many):
        if statement.startswith("INSERT INTO ecosystem_event"):
            assert "RETURNING" not in statement
            writes.append(1)

    assert integration_sync.synchronize(iid) == {"accepted": 100}
    assert len(writes) == 2
    assert integration_sync.synchronize(iid) == {"accepted": 0}
    events[:] = [EventInput(external_id=str(i), kind="evidence", title="late") for i in range(100, 200)]
    events.append(("bad", "evidence", b"\xff"))
    with pytest.raises(UnicodeDecodeError):
        integration_sync.synchronize(iid)
    with factory() as db:
        rows = list(db.scalars(select(IntegrationEvent)))
        assert len(rows) == 100
        assert all(r.payload["title"] == "first" for r in rows)
        assert sorted(db.execute(select(SyncRun.state, SyncRun.accepted))) == [
            ("failed", 0), ("success", 0), ("success", 100)]
    events.pop()
    record = integration_sync._record

    def reject_success(db, key, started, state, accepted):
        if state == "success":
            raise ValueError("fixture audit failure")
        record(db, key, started, state, accepted)

    monkeypatch.setattr(integration_sync, "_record", reject_success)
    with pytest.raises(ValueError, match="fixture audit failure"):
        integration_sync.synchronize(iid)
    with factory() as db:
        assert len(list(db.scalars(select(IntegrationEvent.id)))) == 100
        assert list(db.scalars(select(SyncRun.state))).count("failed") == 2

    from unittest.mock import patch
    called = []
    assert integration_sync.synchronize(iid, scheduled=True) == {"accepted": 0}
    monkeypatch.setattr(integration_sync, "synchronize", lambda key, *, scheduled, page_cache: called.append((key, scheduled, page_cache)))
    with patch.dict(integration_sync.os.environ, {}, clear=True):
        integration_sync.synchronize_all()
        assert called == []
        integration_sync.os.environ[f"PROJECTBOARD_INTEGRATION_{iid.hex.upper()}_URL"] = "https://fixture.invalid"
        integration_sync.synchronize_all()
        assert called == [(iid, True, None)]
    engine.dispose()


def test_compact_page_keeps_first_and_discards_provider_details():
    rid = uuid4()
    rows = [{"sha": "abc", "commit": {"message": title}, "extra": "payload"}
            for title in ("original", "duplicate")]
    assert compact_page(rid, "commits", rows) == [
        dict(repository_id=rid, kind="commits", external_id="abc", title="original", state="")]
    with pytest.raises(KeyError):
        compact_page(rid, "commits", rows + [{}])


def test_heartbeat_coalesces_bursts_but_retries_failed_writes(monkeypatch):
    writes = []
    now = [10.0]

    def touch(role):
        writes.append(role)
        if len(writes) == 1:
            raise OSError("fixture")

    monkeypatch.setattr(worker_health, "heartbeat", touch)
    monkeypatch.setattr(worker_health.time, "monotonic", lambda: now[0])
    pulse = worker_health.heartbeat_writer("repository")
    with pytest.raises(OSError):
        pulse()
    pulse()
    now[0] += 14.99
    pulse()
    assert len(writes) == 2
    now[0] += 0.02
    pulse()
    assert writes == ["repository"] * 3


@pytest.mark.parametrize("event_limit,page_limit", [(1, 10), (10, 1)])
def test_overflow_closes_session_without_returning_a_partial_poll(monkeypatch, event_limit, page_limit):
    import httpx
    from projectboard import native_adapters as adapters

    iid = uuid4()
    prefix = f"PROJECTBOARD_INTEGRATION_{iid.hex.upper()}_"
    for key, value in dict(URL="https://fixture.invalid", TARGET="test", USERNAME="fixture",
                           PASSWORD="fixture").items():
        monkeypatch.setenv(prefix + key, value)
    monkeypatch.setattr(adapters, "MAX_EVENTS", event_limit)
    monkeypatch.setattr(adapters, "MAX_PAGES", page_limit)
    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/login"):
            return httpx.Response(200, headers={"Set-Cookie": "projectbrain_session=test; Path=/"},
                                  json={"data": {"csrfToken": "fixture"}})
        if request.url.path.endswith("/logout"):
            assert request.headers["X-CSRF-Token"] == "fixture"
            return httpx.Response(200)
        return httpx.Response(200, json={"data": dict(
            page=1, hasNextPage=True, items=[{"id": 1}, {"id": 2}])})

    client = httpx.Client
    monkeypatch.setattr(adapters.httpx, "Client", lambda **options: client(
        transport=httpx.MockTransport(respond), **options))
    with pytest.raises(ValueError, match="limit exceeded|Invalid ProjectBrain evidence pagination"):
        adapters.fetch("projectbrain", iid)
    assert calls == ["/api/auth/login", "/api/projects/test/evidence", "/api/auth/logout"]


def test_idle_issue_pass_never_opens_http_client(monkeypatch):
    from projectboard import issue_sync

    monkeypatch.setenv("GITEA_BASE_URL", "https://fixture.invalid")
    monkeypatch.setenv("GITEA_ISSUE_TOKEN", "fixture")
    monkeypatch.setattr(issue_sync, "claim", lambda *args: None)
    monkeypatch.setattr(issue_sync.httpx, "Client", lambda **kw: pytest.fail("idle TLS setup"))
    assert not issue_sync.sync_once(factory=object())


@pytest.mark.parametrize("status,prior,expected", [
    ("active", 0, "processed"), ("archived", 0, "retry"), ("archived", 4, "failed")
])
def test_claim_coalesces_state_and_attempts(monkeypatch, status, prior, expected):
    from datetime import datetime, timezone
    from projectboard import integration_worker as worker
    from projectboard.core_models import Project
    from projectboard.context_changes import ContextChange

    engine = create_engine("sqlite://")
    factory = sessionmaker(engine)
    locks = []

    @event.listens_for(engine, "connect")
    def register(conn, _):
        conn.create_function("hashtextextended", 2, lambda key, seed: key)
        conn.create_function("pg_advisory_xact_lock", 1, locks.append)

    for model in (Project, Integration, IntegrationEvent, ContextChange):
        model.__table__.create(engine)
    pid, iid, eid = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    with factory.begin() as db:
        db.add(Project(id=pid, workspace_id=uuid4(), key="PB", name="fixture", status=status))
        db.add(Integration(id=iid, project_id=pid, source="projectbrain"))
        db.add(IntegrationEvent(id=eid, integration_id=iid, external_id="x", kind="evidence",
                                attempts=prior, payload={"n": 1}, received_at=now, next_attempt=now))
    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def record(conn, cursor, statement, params, context, many):
        statements.append(statement.split()[0])
        if statement.startswith("SELECT"):
            assert "ecosystem_event.payload" not in statement
            assert "ecosystem_event.external_id" not in statement
        if statement.startswith("INSERT"):
            assert "SELECT" in statement and "ecosystem_event.payload" in statement

    monkeypatch.setattr(worker, "session_factory", lambda: factory)
    assert worker.process_one()
    assert statements.count("SELECT") == 2
    assert statements.count("UPDATE") == 1
    assert locks == ([str(pid)] if expected == "processed" else [])
    assert not worker.process_one()
    event.remove(engine, "before_cursor_execute", record)
    with factory() as db:
        row = db.get(IntegrationEvent, eid)
        assert (row.state, row.attempts) == (expected, prior + 1)
        records = list(db.scalars(select(ContextChange.record)))
        assert records == ([dict(id=str(eid), source="projectbrain", kind="evidence",
                                 payload={"n": 1})] if expected == "processed" else [])
    engine.dispose()


def test_worker_response_limit_counts_decoded_bytes(monkeypatch):
    import gzip
    import httpx
    from projectboard import worker_http

    closed = []

    class Compressed(httpx.SyncByteStream):
        def __iter__(self):
            yield gzip.compress(b"[]" + b" " * 65535)

        def close(self):
            closed.append(True)

    def serve(request):
        return httpx.Response(200, stream=Compressed(), headers={"Content-Encoding": "gzip"})

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        monkeypatch.setattr(worker_http, "MAX_RESPONSE_BYTES", 65537)
        assert worker_http.worker_json(client, "GET", "https://fixture.invalid") == []
        monkeypatch.setattr(worker_http, "MAX_RESPONSE_BYTES", 65536)
        with pytest.raises(ValueError, match="too large"):
            worker_http.worker_json(client, "GET", "https://fixture.invalid")
    assert closed == [True, True]


def test_worker_metadata_rejects_oversized_page():
    import httpx
    from types import SimpleNamespace
    from projectboard.git_metadata import fetch_metadata

    provider = SimpleNamespace(base="https://fixture.invalid", token="fixture")
    with httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=[{}] * 51))) as client:
        with pytest.raises(ValueError, match="Invalid metadata page"):
            fetch_metadata(provider, "owner/repo", "commits", client=client)


def test_empty_repository_token_skips_claim(monkeypatch):
    from projectboard import reconcile
    from unittest.mock import MagicMock

    monkeypatch.setenv("GITEA_BASE_URL", "https://fixture.invalid")
    monkeypatch.setenv("GITEA_TOKEN", "")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(reconcile, "session_factory", MagicMock())
    monkeypatch.setattr(reconcile, "claim_repository", lambda *args: pytest.fail("unconfigured claim"))
    assert reconcile.reconcile_once() is False


def test_publication_uses_postgres_json_without_client_payload():
    from sqlalchemy.dialects import postgresql
    from projectboard.integration_worker import publication
    sql = str(publication(uuid4(), uuid4(), "projectbrain").compile(dialect=postgresql.dialect()))
    assert "INSERT INTO context_change" in sql and "json_build_object" in sql
    assert "ecosystem_event.payload" in sql and "WHERE ecosystem_event.id =" in sql

def test_encoded_insert_binds_json_once_postgres():
    from datetime import datetime, timezone
    from sqlalchemy.dialects import postgresql
    raw = b'{"external_id":"a","kind":"test","title":"hello"}'
    stmt = integration_sync.event_insert([("a", "test", raw)], uuid4(), datetime.now(timezone.utc), True)
    compiled = stmt.compile(dialect=postgresql.dialect())
    assert " AS JSON)" in str(compiled) and "RETURNING" not in str(compiled)
    assert raw.decode() in compiled.params.values()


def test_poll_queries_keep_postgres_locks_and_runtime_deadlines():
    from sqlalchemy.dialects import postgresql
    from projectboard import integration_worker, issue_sync, reconcile, recurring
    for stmt, lock, deadline in (
        (integration_worker.EVENT_CLAIM, "OF ecosystem_event ", "due_at"),
        (recurring.SCHEDULE_CLAIM, "OF recurring_schedule ", "due_date"),
        (issue_sync.ISSUE_CLAIM, "OF issue_sync ", "due_at"),
        (reconcile.repository_claim(("gitea", "github")), "", "due_at"),
    ):
        compiled = stmt.compile(dialect=postgresql.dialect())
        assert "FOR UPDATE " + lock + "SKIP LOCKED" in str(compiled)
        assert deadline in compiled.params
        assert "LIMIT" in str(compiled) and "ORDER BY" in str(compiled)


def test_queue_wake_fallback_deadline_and_signal(monkeypatch):
    from unittest.mock import Mock
    from projectboard import integration_worker as worker
    wake = worker.QueueWake()
    stop = Mock()
    stop.is_set.return_value = False
    try:
        wake.wait(stop, 90)
        stop.wait.assert_called_once_with(5)
        conn = wake.conn = Mock()
        driver = conn.connection.driver_connection

        monkeypatch.setattr(worker.time, "monotonic", lambda: 10.)
        waits = []

        def observe(read, write, error, delay):
            waits.append(delay)
            return [driver], [], []

        monkeypatch.setattr(worker.io_select, "select", observe)
        for due, deadline in ((None, 90.), (3., 90.), (None, 17.), (-1., 90.)):
            conn.exec_driver_sql.return_value.scalar.return_value = due
            wake.wait(stop, deadline)
        assert waits == [30., 3., 7., 5.]
        wake._notified(None)
        wake.wait(stop, 90.)
        assert len(waits) == 4 and not wake.signaled
        stop.is_set.return_value = True
        wake.wait(stop, 90.)
        assert len(waits) == 4
    finally:
        wake.close()
    conn.invalidate.assert_called_once()


def test_batch_preserves_project_order(monkeypatch):
    from unittest.mock import Mock, MagicMock
    from projectboard import integration_worker as worker
    db = MagicMock()
    db.__enter__.return_value = db
    db.get_bind.return_value.dialect.name = "sqlite"
    db.execute.return_value.all.return_value = [(1, "A", "x"), (2, "A", "x"), (3, "B", "x")]
    monkeypatch.setattr(worker, "session_factory", lambda: lambda: db)
    deliver = Mock()
    monkeypatch.setattr(worker, "_deliver", deliver)
    assert worker.process_batch() == 2
    assert [call.args[1][0] for call in deliver.call_args_list] == [1, 2]


def test_busy_poll_never_fetches_or_unlocks_another_owner(monkeypatch):
    from unittest.mock import MagicMock
    factory = MagicMock()
    engine = factory.kw["bind"]
    engine.dialect.name = "postgresql"
    connection = engine.connect.return_value.__enter__.return_value
    connection.scalar.return_value = False
    monkeypatch.setattr(integration_sync, "session_factory", lambda: factory)
    monkeypatch.setattr(integration_sync, "fetch", lambda *a, **k: pytest.fail("duplicate poll"))
    with pytest.raises(integration_sync.PollBusy):
        integration_sync.synchronize(uuid4())
    assert connection.scalar.call_count == 1


def test_metadata_transport_pool_separates_providers_and_clears_cookies():
    from contextlib import ExitStack
    from projectboard.reconcile import metadata_client
    with ExitStack() as stack:
        pool = (stack, {})
        with metadata_client(pool, "gitea") as client:
            client.cookies.set("session", "synthetic")
        with metadata_client(pool, "gitea") as reused:
            assert reused is client and not reused.cookies
        with metadata_client(pool, "github") as other:
            assert other is not client and not other.cookies
    assert client.is_closed and other.is_closed


def test_repository_wakes_only_drain_when_readable(monkeypatch):
    from unittest.mock import Mock
    from projectboard import integration_worker as worker
    wake = worker.QueueWake(repository=True)
    stop = Mock()
    stop.is_set.return_value = False
    try:
        wake.wait(stop, None)
        stop.wait.assert_called_once_with(10)
        conn = wake.conn = Mock()
        driver = conn.connection.driver_connection
        ready = []
        monkeypatch.setattr(worker.io_select, "select", lambda *args: (ready, [], []))
        wake.wait(stop, None)
        conn.exec_driver_sql.assert_not_called()
        ready.append(driver)
        wake.wait(stop, None)
        conn.exec_driver_sql.assert_called_once_with("SELECT 1")
    finally:
        wake.close()
    conn.invalidate.assert_called_once()


def test_packed_publication_uses_fixed_sql_and_preserves_wire_order():
    import json
    from unittest.mock import Mock
    from sqlalchemy.dialects import postgresql
    db = Mock()
    db.get_bind.return_value.dialect.name = "postgresql"
    db.execute.return_value.rowcount = 1
    packed = integration_sync.PackedPoll()
    try:
        for n in range(513):
            packed.append_encoded(EventInput(external_id=str(n % 512), kind="evidence",
                                             title=f"🌱,{n}").model_dump_json().encode())
        groups = list(integration_sync.insert_groups(db, packed, uuid4(), None))
        assert groups == [(512, 1), (1, 1)]
        calls = db.execute.call_args_list
        assert calls[0].args[0] is calls[1].args[0] is integration_sync.PACKED_INSERT
        assert set(integration_sync.PACKED_INSERT.compile(dialect=postgresql.dialect()).params) == {
            "iid", "stamp", "body"}
        decoded = [e for call in calls for e in json.loads(b"[" + call.args[1]["body"] + b"]")]
        assert [e["title"] for e in decoded] == [f"🌱,{n}" for n in range(513)]
        assert decoded[0]["external_id"] == decoded[-1]["external_id"]
        packed.body.truncate(packed.ends[-1] - 1)
        with pytest.raises(OSError):
            list(packed.chunks())
    finally:
        packed.close()


@pytest.mark.parametrize("affected", [0, 1, 2])
def test_group_publication_requires_exact_cardinality(affected):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from projectboard import integration_worker as worker
    db = MagicMock()
    db.execute.return_value.rowcount = affected
    pid = uuid4()
    rows = [(SimpleNamespace(id=uuid4()), pid, "test") for _ in range(2)]
    assert worker._deliver_group(db, rows) == (affected == 2)
    assert db.execute.call_args.args[1] == {"pid": str(pid), "ids": [str(r[0].id) for r in rows]}
    assert (db.begin_nested.return_value.__exit__.call_args.args[0] is None) == (affected == 2)


def test_failed_group_rolls_back_before_individual_recovery(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from projectboard import integration_worker as worker
    db = MagicMock()
    db.__enter__.return_value = db
    db.get_bind.return_value.dialect.name = "postgresql"
    pid = uuid4()
    rows = [(SimpleNamespace(id=uuid4()), pid, "test") for _ in range(3)]
    db.execute.return_value.all.return_value = rows
    db.execute.return_value.rowcount = 2
    seen = []
    def deliver(session, row, now):
        assert session.begin_nested.return_value.__exit__.call_args.args[0] is ValueError
        seen.append(row[0].id)
    monkeypatch.setattr(worker, "session_factory", lambda: lambda: db)
    monkeypatch.setattr(worker, "_deliver", deliver)
    assert worker.process_batch() == 3
    assert seen == [r[0].id for r in rows]
