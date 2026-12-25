import logging
import os
import signal
from datetime import datetime, timedelta, timezone
from threading import Event
from functools import lru_cache
from contextlib import contextmanager, ExitStack

import httpx
from sqlalchemy import and_, bindparam, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import load_only

from .activity_models import RepositoryActivity
from .database import session_factory
from .git_metadata import fetch_metadata, normalize, repository_available
from .git_provider import GiteaProvider
from .github_provider import GitHubProvider
from .repository_models import ProjectRepository, Repository
from .webhook_models import WebhookDelivery
from .worker_health import heartbeat_writer
from .issue_sync import sync_once as issue_sync_once

log = logging.getLogger(__name__)
PAGE_SIZE = 50
CATEGORIES = ("commits", "pulls", "releases")
OPTIONAL = {"pulls", "releases"}
LEASE = timedelta(minutes=5)
# A repository the token cannot read stays that way until someone acts; other failures usually pass by themselves.
DENIED = {401, 403, 404, 410, 451}
MAX_BACKOFF = timedelta(hours=1)
MAX_DENIED_BACKOFF = timedelta(hours=24)


def sync_commits(fetch, checkpoint):
    """Ingest recent commits and advance one pinned history or catch-up page."""
    rows = fetch(1)
    if not rows:
        return rows, {}, True

    head = rows[0]["sha"]
    previous = checkpoint.get("head")
    anchor = checkpoint.get("anchor")
    track = checkpoint.get("track")
    page = checkpoint.get("page", 2)
    if previous is None:
        previous = head
        if len(rows) == PAGE_SIZE:
            return rows, {"head": head, "history": head, "history_page": 2}, True

    if head != previous and not anchor:
        if len(rows) < PAGE_SIZE or any(row["sha"] == previous for row in rows):
            previous = head
        else:
            anchor, track, page = head, previous, 2

    history = checkpoint.get("history")
    history_page = checkpoint.get("history_page", 2)
    if anchor:
        try:
            gap = fetch(page, sha=anchor)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 422):
                raise
            # A force push or garbage collection removed the pinned commit.
            return rows, {"head": head, "history": head, "history_page": 2}, False
        for index, row in enumerate(gap):
            if row["sha"] == track:
                gap = gap[:index]
                break
        rows.extend(gap)
        if len(gap) < PAGE_SIZE:
            previous, anchor, track, page = anchor, None, None, 2
        else:
            page += 1
    elif history:
        try:
            older = fetch(history_page, sha=history)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 422):
                raise
            older = []
            history, history_page = head, 2
        else:
            if len(older) < PAGE_SIZE:
                history, history_page = None, 2
            else:
                history_page += 1
        rows.extend(older)

    return rows, {
        "head": previous, "anchor": anchor, "track": track, "page": page,
        "history": history, "history_page": history_page,
    }, previous == head


def sync_mutable(fetch, page):
    """Poll recent objects and revisit older mutable PRs and releases."""
    rows = fetch(1)
    if len(rows) < PAGE_SIZE:
        return rows, 2
    older = fetch(page)
    return rows + older, page + 1 if len(older) == PAGE_SIZE else 2


@lru_cache(maxsize=3)
def repository_claim(kinds):
    # Only the query shape is cached. Hosts, times and leases are rebound.
    candidate = (
        select(Repository.id)
        .where(or_(*(and_(Repository.provider == kind, Repository.instance == bindparam("base_" + kind))
                     for kind in kinds)),
               # PB-2104: a repository that no project links to has no reader, so it is not polled.
               Repository.id.in_(select(ProjectRepository.repository_id)),
               or_(Repository.sync_after.is_(None), Repository.sync_after <= bindparam("due_at")),
               or_(Repository.sync_lease_until.is_(None), Repository.sync_lease_until <= bindparam("due_at")))
        .order_by(Repository.sync_after.asc().nulls_first(), Repository.id)
        .limit(1).with_for_update(skip_locked=True).correlate(None)
    )
    return (update(Repository.__table__).where(Repository.id == candidate.scalar_subquery())
            .values(sync_lease_until=bindparam("lease_end"), sync_after=bindparam("next_poll"))
            .returning(Repository.id, Repository.provider, Repository.full_name, Repository.sync_checkpoint))


def claim_repository(factory, providers, now, interval):
    if not providers:
        return None
    lease = now + LEASE
    params = {"base_" + kind: provider.base for kind, provider in providers.items()}
    params.update(due_at=now, lease_end=lease, next_poll=now + interval)
    with factory() as db, db.begin():
        row = db.execute(repository_claim(tuple(sorted(providers))), params).one_or_none()
        if row is None:
            return None
        return row.id, row.provider, row.full_name, row.sync_checkpoint or {}, lease


def failure(exc):
    """A short reason without URLs or provider text, and the HTTP status when there is one."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}", exc.response.status_code
    return type(exc).__name__, None


def backoff(interval, failures, status):
    """Wait time after `failures` passes in a row that fetched nothing."""
    limit = MAX_DENIED_BACKOFF if status in DENIED else MAX_BACKOFF
    return max(interval, min(limit, interval * 2 ** min(max(failures, 1) - 1, 12)))


def drop_disabled(errors, pages, available):
    """Pulls or releases can be switched off per repository and then answer 404. While the repository itself is
    readable, such a part counts as empty instead of holding back the whole repository."""
    missing = [kind for kind, (_, status) in errors.items() if kind in OPTIONAL and status == 404]
    if missing and (pages or available()):
        for kind in missing:
            del errors[kind]
            pages[kind] = []


def record_outcome(repo, errors, pages, planned, started, interval):
    """Keep the reason of a failed pass on the repository and slow down while nothing can be fetched."""
    if errors:
        kind, (reason, status) = next(iter(errors.items()))
        repo.last_error, repo.last_error_status = f"{kind}: {reason}"[:200], status
        repo.sync_failures = 0 if pages else repo.sync_failures + 1
        # A webhook may have asked for an earlier pass in the meantime; leave that request alone.
        if not pages and repo.sync_after == planned:
            repo.sync_after = started + backoff(interval, repo.sync_failures, status)
    else:
        repo.last_error = repo.last_error_status = None
        repo.sync_failures = 0


def project_metadata(kind, rows):
    """Drop provider detail before a history fetch, without validating skipped gap rows."""
    keys = {"commits": ("sha", "commit"), "pulls": ("number", "title", "state"),
            "releases": ("id", "name", "tag_name", "draft")}[kind]
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue  # preserve existing validation and checkpoint failure paths
        item = {key: row[key] for key in keys if key in row}
        if kind == "commits" and isinstance(item.get("commit"), dict):
            commit = item["commit"]
            item["commit"] = {"message": commit["message"]} if "message" in commit else {}
            title = item["commit"]
            field = "message"
        else:
            title = item
            field = "title" if kind == "pulls" else ("name" if item.get("name") else "tag_name")
        if isinstance(title.get(field), str):
            title[field] = title[field][:500]
        rows[index] = item
    return rows


def compact_page(rid, kind, rows):
    unique = {}
    for row in rows:
        values = normalize(kind, row)
        if values["external_id"] not in unique:
            values.update(repository_id=rid, kind=kind)
            unique[values["external_id"]] = values
    return list(unique.values())


def store_page(db, values):
    if not values:
        return
    stmt = insert(RepositoryActivity).values(values)
    db.execute(stmt.on_conflict_do_update(
        index_elements=["repository_id", "kind", "external_id"],
        set_={"title": stmt.excluded.title, "state": stmt.excluded.state},
        where=or_(
            RepositoryActivity.title != stmt.excluded.title,
            RepositoryActivity.state != stmt.excluded.state,
        ),
    ))


@contextmanager
def metadata_client(pool, provider):
    # At most one idle connection per configured provider. Never share
    # cookies or authorization headers across tasks.
    options = dict(timeout=15, follow_redirects=False, trust_env=False,
                   limits=httpx.Limits(max_connections=1, max_keepalive_connections=1, keepalive_expiry=30))
    if pool is None:
        with httpx.Client(**options) as client:
            yield client
        return
    stack, clients = pool
    if provider not in clients:
        clients[provider] = stack.enter_context(httpx.Client(**options))
    client = clients[provider]
    try:
        yield client
    finally:
        client.cookies.clear()


def reconcile_once(stop=None, *, now=None, interval=timedelta(minutes=5), pulse=lambda: None, pool=None):
    factory = session_factory()
    providers = {}
    for kind, provider_class in (("gitea", GiteaProvider), ("github", GitHubProvider)):
        try:
            provider = provider_class()
            if provider.token:
                providers[kind] = provider
        except (KeyError, ValueError):
            continue
    if not providers:
        with factory() as db:
            db.execute(text("SELECT 1"))
        return False

    started = now or datetime.now(timezone.utc)
    claim = claim_repository(factory, providers, started, interval)
    if claim is None:
        return False
    rid, provider_type, name, checkpoint, lease = claim
    pages = {}
    errors = {}
    caught_up = False
    with metadata_client(pool, provider_type) as client:
        for kind in CATEGORIES:
            if stop is not None and stop.is_set():
                break

            def fetch(page, *, sha=None):
                pulse()
                result = fetch_metadata(providers[provider_type], name, kind, page, client=client, sha=sha)
                return project_metadata(kind, result) if page == 1 else result

            try:
                if kind == "commits":
                    rows, checkpoint[kind], caught_up = sync_commits(fetch, checkpoint.get(kind, {}))
                else:
                    rows, checkpoint[kind] = sync_mutable(fetch, checkpoint.get(kind, 2))
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                errors[kind] = failure(exc)
                if kind == "commits" and errors[kind][1] == 409:
                    # Gitea and GitHub answer 409 for a repository without any commit.
                    del errors[kind]
                    pages[kind], caught_up = [], True
            else:
                # Validation failures must still abort the checkpoint transaction.
                pages[kind] = compact_page(rid, kind, rows)
                del rows

        def available():
            pulse()
            try:
                return repository_available(providers[provider_type], name, client)
            except (httpx.HTTPError, ValueError):
                return False

        drop_disabled(errors, pages, available)
    for kind, (reason, _) in errors.items():
        log.warning("Repository %s %s sync failed (%s)", rid, kind, reason)

    with factory() as db, db.begin():
        repo = db.scalar(select(Repository).options(load_only(
            Repository.id, Repository.sync_lease_until, Repository.sync_after, Repository.sync_failures,
        )).where(Repository.id == rid).with_for_update())
        if repo is None or repo.sync_lease_until != lease:
            return True
        for values in pages.values():
            store_page(db, values)
        repo.sync_checkpoint = checkpoint
        repo.sync_lease_until = None
        complete = len(pages) == len(CATEGORIES) and caught_up
        record_outcome(repo, errors, pages, started + interval, started, interval)
        if complete:
            repo.synced_at = started
            db.execute(update(WebhookDelivery).where(
                WebhookDelivery.repository_id == rid,
                WebhookDelivery.received_at <= started,
                WebhookDelivery.processed.is_(False),
            ).values(processed=True))
    return True


def main():
    from .database import worker_process
    worker_process()
    logging.basicConfig(level=logging.INFO)
    interval = timedelta(seconds=max(60, int(os.getenv("GITEA_SYNC_INTERVAL", "300"))))
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    pulse = heartbeat_writer("repository")

    from .integration_worker import QueueWake
    with ExitStack() as stack:
        wake = QueueWake(repository=True)
        stack.callback(wake.close)
        previous = signal.set_wakeup_fd(wake.writer.fileno())
        stack.callback(signal.set_wakeup_fd, previous)
        run_loop(stop, interval, pulse, (stack, {}), wake)


def run_loop(stop, interval, pulse, pool, wake):
    while not stop.is_set():
        try:
            wake.connect()
            # A configured issue client performs a durable claim even when
            # no work is due. Avoid a second SELECT 1 for issue-only workers.
            checked = False
            if os.getenv("GITEA_ISSUE_TOKEN") and not (os.getenv("GITEA_TOKEN") or os.getenv("GITHUB_TOKEN")):
                from .issue_sync import GiteaIssues
                try:
                    adapter = GiteaIssues()
                except (KeyError, ValueError):
                    pass
                else:
                    try:
                        processed = issue_sync_once(gitea=adapter)
                        checked = True
                    finally:
                        adapter.close()
            if not checked:
                processed = reconcile_once(stop, interval=interval, pulse=pulse, pool=pool)
            pulse()
            if not checked and not stop.is_set():
                processed = issue_sync_once() or processed
                pulse()
        except Exception as exc:
            log.warning("Reconciliation unavailable (%s)", type(exc).__name__)
            processed = False
        if not processed:
            wake.wait(stop, None)


if __name__ == "__main__":
    main()
