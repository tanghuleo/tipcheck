"""Which trading day a scan should cover.

Massive publishes each day's prices at about 8:15 PM Eastern. A scheduled run can start
hours late (GitHub delays scheduled workflows when it is busy), so "today" is not safe:
a run that starts after midnight would ask for a day that hasn't traded yet.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
PUBLISHED_HOUR = 20  # prices are out by 8:15 PM Eastern; the nightly run starts at 8:30


def latest_closed_day(now: datetime | None = None) -> date:
    """The most recent weekday whose closing prices should be published by `now`.

    Market holidays are not skipped here: the scan sees an empty day and writes nothing.
    """
    now = (now or datetime.now(EASTERN)).astimezone(EASTERN)
    day = now.date() if now.hour >= PUBLISHED_HOUR else now.date() - timedelta(days=1)
    while day.weekday() >= 5:  # Saturday or Sunday
        day -= timedelta(days=1)
    return day
