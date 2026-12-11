import logging
import os
import signal
from datetime import datetime, timedelta, timezone
from threading import Event

import httpx
from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert

from .activity_models import RepositoryActivity
from .database import session_factory
from .git_metadata import fetch_metadata, normalize
from .git_provider import GiteaProvider
from .github_provider import GitHubProvider
from .repository_models import Repository
from .webhook_models import WebhookDelivery
from .worker_health import heartbeat
from .issue_sync import sync_once as issue_sync_once

log = logging.getLogger(__name__)
PAGE_SIZE = 50
CATEGORIES = ("commits", "pulls", "releases")
LEASE = timedelta(minutes=5)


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


def claim_repository(factory, providers, now, interval):
    with factory() as db, db.begin():
        repo = db.scalar(
            select(Repository)
            .where(
                or_(*(and_(Repository.provider == kind, Repository.instance == provider.base)
                      for kind, provider in providers.items())),
                or_(Repository.sync_after.is_(None), Repository.sync_after <= now),
                or_(Repository.sync_lease_until.is_(None), Repository.sync_lease_until <= now),
            )
            .order_by(Repository.sync_after.asc().nulls_first(), Repository.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if repo is None:
            return None
        lease = now + LEASE
        repo.sync_lease_until = lease
        repo.sync_after = now + interval
        return repo.id, repo.provider, repo.full_name, repo.sync_checkpoint or {}, lease


def store_page(db, rid, kind, rows):
    unique = {}
    for row in rows:
        values = normalize(kind, row)
        unique.setdefault(values["external_id"], dict(repository_id=rid, kind=kind, **values))
    if not unique:
        return
    stmt = insert(RepositoryActivity).values(list(unique.values()))
    db.execute(stmt.on_conflict_do_update(
        index_elements=["repository_id", "kind", "external_id"],
        set_={"title": stmt.excluded.title, "state": stmt.excluded.state},
        where=or_(
            RepositoryActivity.title != stmt.excluded.title,
            RepositoryActivity.state != stmt.excluded.state,
        ),
    ))


def reconcile_once(stop=None, *, now=None, interval=timedelta(minutes=5), pulse=lambda: None):
    factory = session_factory()
    providers = {}
    for kind, provider_class in (("gitea", GiteaProvider), ("github", GitHubProvider)):
        try:
            providers[kind] = provider_class()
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
    caught_up = False
    with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
        for kind in CATEGORIES:
            if stop is not None and stop.is_set():
                break

            def fetch(page, *, sha=None):
                pulse()
                return fetch_metadata(providers[provider_type], name, kind, page, client=client, sha=sha)

            try:
                if kind == "commits":
                    rows, checkpoint[kind], caught_up = sync_commits(fetch, checkpoint.get(kind, {}))
                else:
                    rows, checkpoint[kind] = sync_mutable(fetch, checkpoint.get(kind, 2))
                pages[kind] = rows
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                log.warning("Repository %s %s sync failed (%s)", rid, kind, type(exc).__name__)

    with factory() as db, db.begin():
        repo = db.scalar(select(Repository).where(Repository.id == rid).with_for_update())
        if repo is None or repo.sync_lease_until != lease:
            return True
        for kind, rows in pages.items():
            store_page(db, rid, kind, rows)
        repo.sync_checkpoint = checkpoint
        repo.sync_lease_until = None
        if len(pages) == len(CATEGORIES) and caught_up:
            repo.synced_at = started
            db.execute(update(WebhookDelivery).where(
                WebhookDelivery.repository_id == rid,
                WebhookDelivery.received_at <= started,
                WebhookDelivery.processed.is_(False),
            ).values(processed=True))
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    interval = timedelta(seconds=max(60, int(os.getenv("GITEA_SYNC_INTERVAL", "300"))))
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    def pulse():
        heartbeat("repository")

    while not stop.is_set():
        try:
            processed = reconcile_once(stop, interval=interval, pulse=pulse)
            pulse()
            if not stop.is_set():
                processed = issue_sync_once() or processed
                pulse()
        except Exception as exc:
            log.warning("Reconciliation unavailable (%s)", type(exc).__name__)
            processed = False
        if not processed:
            stop.wait(10)


if __name__ == "__main__":
    main()
