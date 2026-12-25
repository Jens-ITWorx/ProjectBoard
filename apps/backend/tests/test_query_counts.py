"""PB-1202: readiness, the verification report and the roadmap cost a fixed number of queries, whatever the task count,
and bulk evaluation gives exactly what the per-task evaluation gave."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from sqlalchemy import event, select
from test_core_api import client  # noqa: F401  (fixture)
from projectboard import core, planning_routes, verification_routes
from projectboard.core_models import Project, Task
from projectboard.planning_models import Milestone, TaskPlan
from projectboard.verification_engine import evaluate, evaluate_many
from projectboard.verification_models import Criterion, Evidence, Review

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def build(db, pid, start, count):
    """Tasks with a mix of no criteria, optional and inactive criteria, pending, rejected and approved evidence."""
    milestones = [Milestone(project_id=pid, name=f"M{start}-{i}", due_date=date(2026, 12, 20 + i)) for i in range(3)]
    db.add_all(milestones)
    db.flush()
    for n in range(start, start + count):
        t = Task(project_id=pid, number=n, title=f"Task {n}", description="", status=["ready", "done", "verification"][n % 3],
                 priority="normal", blocker="Waiting" if n % 11 == 0 else None)
        db.add(t)
        db.flush()
        db.add(TaskPlan(task_id=t.id, milestone_id=milestones[n % 3].id))
        if n % 4 == 0:
            continue  # no criteria: passes
        crit = Criterion(task_id=t.id, description="Tests pass", required=True)
        optional = Criterion(task_id=t.id, description="Docs", required=False)
        old = Criterion(task_id=t.id, description="Old", required=True, active=False)
        db.add_all([crit, optional, old])
        db.flush()
        for i, c in enumerate([crit, optional]):
            e = Evidence(criterion_id=c.id, kind="ci", reference=f"run {n}-{i}", submitted_by="alice", created_at=T0 + timedelta(minutes=n))
            db.add(e)
            db.flush()
            if n % 4 == 1:
                continue  # pending
            db.add(Review(evidence_id=e.id, decision="rejected", reviewer="bob", note="", created_at=T0 + timedelta(hours=1)))
            if n % 4 == 3:  # later approval wins
                db.add(Review(evidence_id=e.id, decision="approved", reviewer="bob", note="", created_at=T0 + timedelta(hours=2)))


def per_task(db, task_id):
    """The pre-PB-1202 evaluation, kept here as the reference."""
    results = []
    for c in db.scalars(select(Criterion).where(Criterion.task_id == task_id, Criterion.active.is_(True)).order_by(*Criterion.in_order())):
        items = []
        for e in db.scalars(select(Evidence).where(Evidence.criterion_id == c.id).order_by(Evidence.created_at, Evidence.id)):
            reviews = list(db.scalars(select(Review).where(Review.evidence_id == e.id).order_by(Review.created_at.desc(), Review.id.desc())))
            items.append({"id": e.id, "kind": e.kind, "reference": e.reference, "attestation": e.attestation, "submitted_by": e.submitted_by,
                          "decision": reviews[0].decision if reviews else "pending", "self_reviewed": bool(reviews and reviews[0].self_review),
                          "reviews": [{"id": r.id, "decision": r.decision, "reviewer": r.reviewer, "note": r.note, "created_at": r.created_at,
                                       "self_review": bool(r.self_review)} for r in reviews]})
        results.append({"id": c.id, "description": c.description, "required": c.required, "passed": any(e["decision"] == "approved" for e in items), "evidence": items})
    return {"passed": all(c["passed"] for c in results if c["required"]), "criteria": results}


def count_queries(engine, call):
    seen = []
    listener = lambda *args, **kwargs: seen.append(1)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        call()
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    return len(seen)


def test_queries_stay_constant_as_tasks_grow(client, monkeypatch):  # noqa: F811
    c, wid = client
    for module in (verification_routes, planning_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Load", "key": "LD"}).json()["id"]
    factory = core.session_factory()
    engine = factory.kw["bind"]
    base = f"/api/v1/projects/{pid}"
    routes = [base + "/release-readiness", base + "/verification-report", base + "/roadmap"]

    def measure():
        def get(url):
            assert c.get(url).status_code == 200
        return {url.rsplit("/", 1)[1]: count_queries(engine, lambda: get(url)) for url in routes}

    with factory() as db, db.begin():
        build(db, UUID(pid), 1, 10)
    small = measure()
    with factory() as db, db.begin():
        build(db, UUID(pid), 11, 290)
    large = measure()
    assert small == large, (small, large)
    assert c.get(base + "/release-readiness").json()["total"] == 300


def test_bulk_evaluation_matches_per_task_evaluation(client):  # noqa: F811
    c, wid = client
    pid = UUID(c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Eq", "key": "EQ"}).json()["id"])
    factory = core.session_factory()
    with factory() as db, db.begin():
        build(db, pid, 1, 24)
    with factory() as db:
        ids = list(db.scalars(select(Task.id).where(Task.project_id == pid).order_by(Task.number)))
        bulk = evaluate_many(db, ids)
        for tid in ids:
            assert bulk[tid] == per_task(db, tid) == evaluate(db, tid)
        passed = Counter(bulk[t]["passed"] for t in ids)
        assert passed[True] and passed[False]  # the data covers both outcomes
        assert evaluate_many(db, []) == {}
        assert db.scalar(select(Project.key).where(Project.id == pid)) == "EQ"


def test_membership_and_agent_are_one_query(client):  # noqa: F811
    """PB-1203: a task write checks membership, agent and lease without separate membership and agent queries."""
    c, wid = client
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Acc", "key": "AC"}).json()
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Write me"}).json()
    engine = core.session_factory().kw["bind"]
    seen = []
    listener = lambda conn, cursor, statement, *rest: seen.append(statement)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert c.put(f"/api/v1/projects/{p['id']}/tasks/{t['id']}", json={**t, "title": "Written"}).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    access = [s for s in seen if "FROM membership" in s or "FROM agent" in s]
    assert len(access) == 1 and "LEFT OUTER JOIN agent" in access[0], access


LIST_ROUTES = [
    "/api/v1/workspaces",
    "/api/v1/workspaces/{wid}/projects",
    "/api/v1/projects/{pid}/tasks",
    "/api/v1/workspaces/{wid}/summary",
    "/api/v1/projects/{pid}/task-table",
    "/api/v1/projects/{pid}/agent-events",
    "/api/v1/projects/{pid}/review-queue",
    "/api/v1/workspaces/{wid}/planning",
    "/api/v1/workspaces/{wid}/portfolio",
    "/api/v1/workspaces/{wid}/search?q=Task",
    "/api/v1/projects/{pid}/activity",
    "/api/v1/workspaces/{wid}/dashboard",
]


def test_list_and_overview_routes_do_not_grow_with_tasks(client, monkeypatch):  # noqa: F811
    """PB-0902: the screens that list or count tasks cost the same number of queries for 12 tasks as for 300."""
    import importlib
    import pkgutil
    import projectboard
    from projectboard.task_details import TaskDependency

    c, wid = client
    for info in pkgutil.iter_modules(projectboard.__path__):
        module = importlib.import_module(f"projectboard.{info.name}")
        if module is not core and hasattr(module, "session_factory"):
            monkeypatch.setattr(module, "session_factory", core.session_factory)
    pid = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Load", "key": "LD"}).json()["id"]
    factory = core.session_factory()
    engine = factory.kw["bind"]

    def grow(start, count):
        with factory() as db, db.begin():
            build(db, UUID(pid), start, count)
            ids = list(db.scalars(select(Task.id).where(Task.project_id == UUID(pid)).order_by(Task.number)))
            # Every 7th task waits on the task before it, so the dashboard lists blocked tasks with prerequisites.
            db.add_all(TaskDependency(task_id=ids[i], prerequisite_id=ids[i - 1]) for i in range(start - 1, len(ids)) if i and (i + 1) % 7 == 0)

    def measure():
        out = {}
        for route in LIST_ROUTES:
            url = route.replace("{wid}", wid).replace("{pid}", pid)
            out[route] = count_queries(engine, lambda: c.get(url).raise_for_status())
        return out

    grow(1, 12)
    small = measure()
    grow(13, 288)
    large = measure()
    assert small == large, {r: (small[r], large[r]) for r in LIST_ROUTES if small[r] != large[r]}
    dashboard = c.get(f"/api/v1/workspaces/{wid}/dashboard").json()
    assert dashboard["blocked"] and any(x["waiting_on"] for x in dashboard["blocked"])
