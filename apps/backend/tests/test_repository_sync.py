import subprocess
import sys

from projectboard.reconcile import sync_commits, sync_mutable


def test_standalone_worker_resolves_repository_workspace_foreign_key():
    subprocess.run(
        [sys.executable, "-c", """
from projectboard.reconcile import Repository

foreign_key, = Repository.__table__.c.workspace_id.foreign_keys
assert foreign_key.column.table.name == 'workspace'
"""],
        check=True,
        timeout=120,
    )


def test_commit_backfill_is_pinned_and_does_not_restart_when_head_changes():
    history = [{"sha": str(number)} for number in range(120, 0, -1)]
    calls = []

    def fetch(page, *, sha=None):
        calls.append((page, sha))
        start = next(index for index, row in enumerate(history) if row["sha"] == sha) if sha else 0
        start += (page - 1) * 50
        return history[start:start + 50]

    seen = set()
    _, checkpoint, caught_up = sync_commits(fetch, {})
    assert caught_up and calls == [(1, None)]
    seen.update(row["sha"] for row in history[:50])
    history.insert(0, {"sha": "121"})
    for _ in range(2):
        rows, checkpoint, caught_up = sync_commits(fetch, checkpoint)
        seen.update(row["sha"] for row in rows)
        assert caught_up
    assert calls == [(1, None), (1, None), (2, "120"), (1, None), (3, "120")]
    assert seen == {row["sha"] for row in history}
    assert checkpoint["history"] is None


def test_commit_burst_resumes_without_losing_gap():
    history = [{"sha": str(number)} for number in range(300, 0, -1)]

    def fetch(page, *, sha=None):
        origin = 300 - int(sha) if sha else 0
        start = origin + (page - 1) * 50
        return history[start:start + 50]

    rows, state, caught_up = sync_commits(fetch, {"head": "170"})
    assert not caught_up
    assert state["anchor"] == "300" and state["page"] == 3
    assert {row["sha"] for row in rows} == {str(number) for number in range(201, 301)}
    rows, state, caught_up = sync_commits(fetch, state)
    assert caught_up and state["head"] == "300"
    assert {str(number) for number in range(171, 201)} <= {row["sha"] for row in rows}


def test_mutable_entries_revisit_older_pages():
    rows = {1: [{}] * 50, 2: [{}] * 50, 3: [{}] * 9}
    assert sync_mutable(rows.get, 2)[1] == 3
    assert sync_mutable(rows.get, 3)[1] == 2


def test_history_projection_preserves_normalization_without_provider_details():
    from projectboard.reconcile import project_metadata, normalize
    for kind, raw in [
        ("commits", {"sha": "abc", "commit": {"message": "m" * 800, "tree": "hidden"}}),
        ("pulls", {"number": 42, "title": "p" * 800, "state": "open"}),
        ("releases", {"id": 17, "name": "", "tag_name": "t" * 800, "draft": True}),
    ]:
        raw["detail"] = "unused" * 1000
        projected, = project_metadata(kind, [raw])
        assert normalize(kind, projected) == normalize(kind, raw)
        assert "detail" not in projected and len(str(projected)) < 650
    # Invalid rows beyond the pinned gap are ignored until normalization.
    assert project_metadata("commits", [{"sha": "old", "commit": {}}]) == [{"sha": "old", "commit": {}}]
