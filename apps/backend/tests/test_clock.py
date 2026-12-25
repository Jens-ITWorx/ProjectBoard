"""PB-1405: "today" is the Brussels date, also for the dashboard and Focus around midnight."""
from datetime import date, datetime, timezone

from test_core_api import client  # noqa: F401  (fixture)
from projectboard import clock, core, dashboard, planning_routes


def test_today_is_the_brussels_date():
    assert clock.today(datetime(2026, 12, 11, 22, 59, tzinfo=timezone.utc)) == date(2026, 12, 11)
    assert clock.today(datetime(2026, 12, 11, 23, 30, tzinfo=timezone.utc)) == date(2026, 12, 12)  # 00:30 in Brussels
    assert clock.today(datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc)) == date(2026, 7, 2)  # summer time, UTC+2


def test_the_zone_can_be_configured(monkeypatch):
    clock.zone.cache_clear()
    monkeypatch.setenv("PROJECTBOARD_TIME_ZONE", "America/New_York")
    try:
        assert clock.today(datetime(2026, 12, 11, 23, 30, tzinfo=timezone.utc)) == date(2026, 12, 11)
    finally:
        clock.zone.cache_clear()


def test_dashboard_and_focus_use_the_brussels_date_at_half_past_midnight(client, monkeypatch):  # noqa: F811
    c, wid = client
    for module in (dashboard, planning_routes):
        monkeypatch.setattr(module, "session_factory", core.session_factory)

    class AtHalfPastMidnight(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 11, 23, 30, tzinfo=timezone.utc)  # 12 December, 00:30 in Brussels

    monkeypatch.setattr(clock, "datetime", AtHalfPastMidnight)
    p = c.post(f"/api/v1/workspaces/{wid}/projects", json={"name": "Tijd", "key": "TZ"}).json()
    t = c.post(f"/api/v1/projects/{p['id']}/tasks", json={"title": "Gisteren", "priority": "low", "assignee": "alice", "due_date": "2026-12-11"}).json()
    board = c.get(f"/api/v1/workspaces/{wid}/dashboard").json()
    assert board["today"] == "2026-12-12"
    assert [x["id"] for x in board["overdue"]] == [t["id"]]  # in UTC it would still be due today
    assert [x["id"] for x in c.get(f"/api/v1/workspaces/{wid}/planning?mode=focus").json()["tasks"]] == [t["id"]]
