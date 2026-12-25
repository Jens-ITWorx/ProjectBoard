"""Lane filtering must precede the workspace and project limits."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from test_core_api import client  # noqa: F401
from test_hermes_flow import SUBJECT, setup, grant, hermes
from projectboard import core
from projectboard.core_models import Project, Task
from projectboard.planning_models import TaskPlan
from projectboard.task_details import TaskDependency
from projectboard.agent_models import Agent, Lease
from sqlalchemy import select


def test_workspace_queue_lane_before_cap_and_exact_counts(client, monkeypatch):
    c, ws, (pid, hidden, paused) = setup(client, monkeypatch, ("MIXED", "HIDDEN", "PAUSED"))
    grant(c, ws, [pid, paused])
    with core.session_factory()() as db, db.begin():
        def make(project, title, priority="normal", status="ready", **extra):
            task = Task(project_id=UUID(project), number=make.number, board_position=make.number,
                        title=title, priority=priority, status=status, **extra)
            make.number += 1
            db.add(task)
            db.flush()
            return task.id
        make.number = 1
        # Put the high cards first in board order: the previous implementation's per-project cap also hides normal.
        highs = [make(pid, f"High {i}", "high") for i in range(55)]
        normals = [make(pid, f"Normal {i}") for i in range(55)]
        critical = make(pid, "Critical at bottom of board", "critical")
        resume = make(pid, "Resume me", "low", "in_progress")
        db.add(TaskPlan(task_id=resume, assignee=SUBJECT))
        busy = make(pid, "Active lease", "normal", "in_progress")
        db.add(TaskPlan(task_id=busy, assignee=SUBJECT))
        agent = db.scalar(select(Agent).where(Agent.subject == SUBJECT))
        db.add(Lease(task_id=busy, agent_id=agent.id, expires_at=datetime.now(timezone.utc) + timedelta(minutes=5)))
        blocked = make(pid, "Blocked", "normal", blocker="Waiting")
        waiting = make(pid, "Waiting on another card", "high")
        db.add(TaskDependency(task_id=waiting, prerequisite_id=normals[0]))
        make(hidden, "Outside grant", "critical")
        make(paused, "Paused project", "normal")
        db.get(Project, UUID(paused)).status = "paused"
        own = make(pid, "Assigned elsewhere", "high")
        db.add(TaskPlan(task_id=own, assignee="alice"))
        expected_standard = [str(resume)] + [str(tid) for tid in normals[:49]]
        expected_complex = [str(critical)] + [str(tid) for tid in highs[:49]]
    hermes()
    endpoint = ws + "/agent-queue?limit=50"
    standard = c.get(endpoint + "&lane=standard").json()
    complex_ = c.get(endpoint + "&lane=complex").json()
    assert [row["id"] for row in standard["tasks"]] == expected_standard
    assert [row["id"] for row in complex_["tasks"]] == expected_complex
    assert standard["counts"] == complex_["counts"] == {"standard": 56, "complex": 56, "in_progress": 1}
    assert all(row["priority"] in {"normal", "low"} for row in standard["tasks"])
    assert all(row["priority"] in {"high", "critical"} for row in complex_["tasks"])
    assert c.get(endpoint + "&lane=not-a-lane").status_code == 422
    # Unfiltered callers receive the same ordering contract: resumed, critical, high, normal, low.
    assert [row["id"] for row in c.get(endpoint).json()["tasks"]][:2] == [str(resume), str(critical)]
