"""PB-1405: "today" as people in the workspace see it, not the container's UTC date.

The time zone comes from PROJECTBOARD_TIME_ZONE (default Europe/Brussels); the web client uses the same zone, so
server and client agree on the date around midnight. An unknown zone name fails loudly at first use.
"""
import os
from datetime import date, datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

DEFAULT_TIME_ZONE = "Europe/Brussels"


@lru_cache(maxsize=None)
def zone(name: str | None = None) -> ZoneInfo:
    return ZoneInfo(name or os.getenv("PROJECTBOARD_TIME_ZONE") or DEFAULT_TIME_ZONE)


def today(now: datetime | None = None) -> date:
    return (now or datetime.now(timezone.utc)).astimezone(zone()).date()
