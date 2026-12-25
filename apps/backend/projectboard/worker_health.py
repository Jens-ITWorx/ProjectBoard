"""Heartbeat probes for the two background services."""

import os
from pathlib import Path
import sys
import time


def heartbeat_path(worker: str) -> Path:
    return Path(os.getenv("PROJECTBOARD_RUNTIME_DIR", "/run/projectboard")) / f"{worker}.heartbeat"


def heartbeat(worker: str):
    heartbeat_path(worker).touch(mode=0o600)


def overdue_path(worker: str) -> Path:
    return heartbeat_path(worker).with_suffix(".overdue")


def report_overdue(worker: str, count: int):
    """PB-2104: a worker that loops but skips its work is not healthy. Replaced as a whole, so a probe never reads half."""
    path = overdue_path(worker)
    fresh = path.with_suffix(".new")
    fresh.write_text(str(count))
    fresh.replace(path)


def overdue(worker: str) -> int:
    try:
        return int(overdue_path(worker).read_text())
    except (OSError, ValueError):
        return 0  # nothing reported yet; the heartbeat covers a worker that never gets that far


def heartbeat_writer(worker: str):
    """One writer per worker loop. Retry immediately after a failed touch."""
    next_write = 0.0

    def pulse():
        nonlocal next_write
        now = time.monotonic()
        if now >= next_write:
            heartbeat(worker)
            next_write = now + 15.0

    return pulse


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in {"integration", "repository"}:
        raise SystemExit(2)
    worker = sys.argv[1]
    max_age = 600
    if worker == "repository":
        max_age = max(max_age, 2 * int(os.getenv("GITEA_SYNC_INTERVAL", "300")))
    try:
        age = time.time() - heartbeat_path(worker).stat().st_mtime
    except OSError:
        raise SystemExit(1) from None
    # File and system clocks differ by a few milliseconds, so a fresh heartbeat can seem to lie just ahead.
    if not -2 <= age < max_age:
        raise SystemExit("No recent heartbeat")
    if count := overdue(worker):
        raise SystemExit(f"{count} enabled integrations without a recent run")
    raise SystemExit(0)


if __name__ == "__main__":
    main()
