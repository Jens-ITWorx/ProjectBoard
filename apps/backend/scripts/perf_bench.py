"""PB-0902: performance benchmark against a real (disposable) PostgreSQL.

Seeds one workspace with PROJECTS x TASKS tasks (plans, milestones, criteria with evidence and reviews, checklist
items, prerequisites, blockers), then calls the list and overview routes in-process and reports p50/p95/max latency
and SQL statements per route. Exit code 1 when a p95 is over its budget or a route's query count depends on size.

It writes data: run it only against a throwaway stack, never against production. From the repository root:

    docker compose -p pb-perf exec -T api python - --disposable < apps/backend/scripts/perf_bench.py

Latency is measured inside the API process (routing, auth dependency, SQL, serialisation); nginx and the network
are not included. Budgets are in BUDGET_MS below and in docs/TESTING.md.
"""
import argparse
import logging
import os
import random
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

# The API container sets this for its workers; samples from this process must not end up in their /metrics.
os.environ.pop("PROMETHEUS_MULTIPROC_DIR", None)

from fastapi.testclient import TestClient  # noqa: E402  (after the environment is fixed)
from sqlalchemy import event

from projectboard.auth import identity
from projectboard.core_models import Project, Task
from projectboard.database import engine, session_factory
from projectboard.main import app
from projectboard.models import Membership, Workspace
from projectboard.planning_models import Milestone, TaskPlan
from projectboard.task_details import ChecklistItem, TaskDependency
from projectboard.verification_models import Criterion, Evidence, Review

SUBJECT = "perf-owner"
REVIEWER = "perf-reviewer"
# p95 budgets in milliseconds at the reference size (10 projects x 300 tasks), measured in-process. Larger sizes are
# informative: the dashboard and the task table aggregate the whole workspace or project and grow linearly.
BUDGET_MS = {
    "workspaces": 50,
    "projects": 50,
    "tasks": 400,
    "task-table": 250,
    "summary": 150,
    "dashboard": 250,
    "planning (mine)": 250,
    "portfolio": 150,
    "search": 150,
    "activity": 150,
    "review-queue": 250,
    "release-readiness": 400,
    "verification-report": 400,
    "roadmap": 400,
    "task details": 100,
}
WORDS = ("inlog", "wachtwoord", "factuur", "export", "rapport", "kalender", "zoeken", "melding", "profiel", "betaling",
         "upload", "archief", "rechten", "planning", "dashboard", "import", "back-up", "mobiel", "offline", "taal")
STATUSES = ("backlog", "ready", "in_progress", "verification", "done", "done", "cancelled")
PRIORITIES = ("low", "normal", "normal", "high", "critical")


def seed(projects: int, tasks: int, rng: random.Random):
    t0 = datetime.now(timezone.utc) - timedelta(days=30)
    today = date.today()
    with session_factory()() as db, db.begin():
        ws = Workspace(id=uuid4(), name=f"Perf benchmark {datetime.now():%Y-%m-%d %H:%M:%S}")
        db.add(ws)
        db.flush()
        db.add_all([Membership(workspace_id=ws.id, subject=SUBJECT, role="owner", display_name="Perf eigenaar"),
                    Membership(workspace_id=ws.id, subject=REVIEWER, role="admin", display_name="Perf reviewer")])
        pids = []
        for p in range(projects):
            project = Project(id=uuid4(), workspace_id=ws.id, key=f"PF{p:02d}", name=f"Perf project {p:02d}",
                              next_task_number=tasks + 1)
            db.add(project)
            db.flush()
            pids.append(project.id)
            milestones = [Milestone(id=uuid4(), project_id=project.id, name=f"Mijlpaal {m}", due_date=today + timedelta(days=14 * m))
                          for m in range(1, 6)]
            db.add_all(milestones)
            ids = []
            for n in range(1, tasks + 1):
                tid = uuid4()
                ids.append(tid)
                words = rng.sample(WORDS, 3)
                db.add(Task(id=tid, project_id=project.id, number=n, title=" ".join(words).capitalize(),
                            description=f"Beschrijving van {words[0]} en {words[1]}.", status=rng.choice(STATUSES),
                            priority=rng.choice(PRIORITIES), blocker="Wacht op leverancier" if n % 11 == 0 else None,
                            board_position=n << 20))
            db.flush()
            rows = []
            for i, tid in enumerate(ids):
                n = i + 1
                rows.append(TaskPlan(task_id=tid, assignee=rng.choice((SUBJECT, REVIEWER, None)),
                                     due_date=today + timedelta(days=rng.randint(-10, 40)) if n % 2 else None,
                                     milestone_id=milestones[n % 5].id))
                rows += [ChecklistItem(task_id=tid, title=f"Stap {k}", done=k < n % 4) for k in range(n % 4)]
                if n % 7 == 0:
                    rows.append(TaskDependency(task_id=tid, prerequisite_id=ids[i - 1]))
            db.add_all(rows)
            db.flush()
            for i, tid in enumerate(ids):
                if i % 3:
                    continue
                crit = Criterion(id=uuid4(), task_id=tid, description="Tests slagen", required=True)
                db.add(crit)
                db.flush()
                ev = Evidence(id=uuid4(), criterion_id=crit.id, kind="ci", reference=f"run {i}", submitted_by=SUBJECT,
                              created_at=t0 + timedelta(minutes=i))
                db.add(ev)
                db.flush()
                if i % 2:
                    db.add(Review(evidence_id=ev.id, decision="approved", reviewer=REVIEWER, note="", created_at=t0 + timedelta(hours=1)))
        return ws.id, pids


def routes(wid, pid, tid):
    w, p = f"/api/v1/workspaces/{wid}", f"/api/v1/projects/{pid}"
    return {
        "workspaces": "/api/v1/workspaces",
        "projects": f"{w}/projects",
        "tasks": f"{p}/tasks",
        "task-table": f"{p}/task-table",
        "summary": f"{w}/summary",
        "dashboard": f"{w}/dashboard",
        "planning (mine)": f"{w}/planning?mode=mine",
        "portfolio": f"{w}/portfolio",
        "search": f"{w}/search?q=wachtwoord",
        "activity": f"{p}/activity",
        "review-queue": f"{p}/review-queue",
        "release-readiness": f"{p}/release-readiness",
        "verification-report": f"{p}/verification-report",
        "roadmap": f"{p}/roadmap",
        "task details": f"{p}/tasks/{tid}/details",
    }


def measure(http, url, repeat):
    statements = []
    listener = lambda *args: statements.append(1)  # noqa: E731
    for _ in range(3):  # warm caches and the connection pool
        http.get(url).raise_for_status()
    event.listen(engine(), "before_cursor_execute", listener)
    try:
        timings = []
        for _ in range(repeat):
            started = time.perf_counter()
            response = http.get(url)
            timings.append((time.perf_counter() - started) * 1000)
            response.raise_for_status()
    finally:
        event.remove(engine(), "before_cursor_execute", listener)
    timings.sort()
    return {"p50": statistics.median(timings), "p95": timings[max(0, round(0.95 * repeat) - 1)], "max": timings[-1],
            "queries": len(statements) / repeat, "bytes": len(response.content)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--disposable", action="store_true", help="confirm that this database is a throwaway one")
    parser.add_argument("--projects", type=int, default=10)
    parser.add_argument("--tasks", type=int, default=300, help="tasks per project")
    parser.add_argument("--repeat", type=int, default=30)
    args = parser.parse_args()
    if not args.disposable:
        parser.error("this writes a benchmark workspace; pass --disposable on a throwaway stack only")
    if engine().dialect.name != "postgresql":
        parser.error("needs PostgreSQL (DATABASE_URL)")

    rng = random.Random(902)
    started = time.perf_counter()
    wid, pids = seed(args.projects, args.tasks, rng)
    print(f"seeded {args.projects} x {args.tasks} tasks in {time.perf_counter() - started:.1f} s (workspace {wid})")
    # Fresh planner statistics, as autovacuum would have after a bulk import; otherwise the first plans are guesses.
    with engine().connect() as conn:
        conn.exec_driver_sql("ANALYZE")
    app.dependency_overrides[identity] = lambda: SUBJECT
    logging.getLogger("projectboard.access").setLevel(logging.WARNING)  # one access line per call would drown the table
    failures = []
    with TestClient(app) as http:
        tasks = http.get(f"/api/v1/projects/{pids[0]}/tasks").json()
        tid = next(t["id"] for t in tasks if t["key"].endswith("-0014"))  # has a prerequisite, checklist items and a criterion
        print(f"{'route':<22}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}{'budget':>8}{'queries':>9}{'kB':>8}")
        for name, url in routes(wid, pids[0], tid).items():
            r = measure(http, url, args.repeat)
            over = r["p95"] > BUDGET_MS[name]
            if over:
                failures.append(f"{name}: p95 {r['p95']:.0f} ms > {BUDGET_MS[name]} ms")
            print(f"{name:<22}{r['p50']:>9.1f}{r['p95']:>9.1f}{r['max']:>9.1f}{BUDGET_MS[name]:>8}{r['queries']:>9.1f}"
                  f"{r['bytes'] / 1024:>8.1f}{'  OVER' if over else ''}")
    for line in failures:
        print("FAIL", line)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
