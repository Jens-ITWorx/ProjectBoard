"""Heartbeat probes for the two background services."""

import os
from pathlib import Path
import sys
import time


def heartbeat_path(worker: str) -> Path:
    return Path(os.getenv("PROJECTBOARD_RUNTIME_DIR", "/run/projectboard")) / f"{worker}.heartbeat"


def heartbeat(worker: str):
    heartbeat_path(worker).touch(mode=0o600)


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
    raise SystemExit(int(not 0 <= age < max_age))


if __name__ == "__main__":
    main()
