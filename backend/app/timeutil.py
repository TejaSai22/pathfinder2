"""Campus time for job deadlines.

A deadline is stored as a wall-clock time with no time zone attached: the job
form saves "end of the chosen day" (23:59:59). It means that time on campus,
so it is compared against the current time in APP_TIMEZONE, not UTC. Without
this, a deadline would end 5-6 hours early in Texas.
"""
import os
import sys
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "America/Chicago"  # UNT, Denton TX


@lru_cache(maxsize=None)
def _zone(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        print(f"WARNING: unknown APP_TIMEZONE {name!r}; comparing deadlines in UTC.", file=sys.stderr)
        return ZoneInfo("UTC")


def campus_timezone():
    return _zone(os.environ.get("APP_TIMEZONE", "").strip() or DEFAULT_TIMEZONE)


def campus_now() -> datetime:
    """The current campus wall-clock time, without tzinfo (like stored deadlines)."""
    return datetime.now(campus_timezone()).replace(tzinfo=None)
