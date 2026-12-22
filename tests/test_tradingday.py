from datetime import date, datetime

from tipcheck.tradingday import EASTERN, latest_closed_day


def at(y, m, d, h, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=EASTERN)


def test_evening_run_scans_the_same_day():
    assert latest_closed_day(at(2026, 12, 21, 20, 30)) == date(2026, 12, 21)  # Monday 8:30 PM


def test_run_that_starts_after_midnight_scans_the_day_before():
    # Monday's scheduled run started at 2:42 AM Tuesday; it must still scan Monday.
    assert latest_closed_day(at(2026, 12, 22, 2, 42)) == date(2026, 12, 21)


def test_weekend_runs_go_back_to_friday():
    assert latest_closed_day(at(2026, 12, 19, 1, 0)) == date(2026, 12, 18)   # Saturday 1 AM
    assert latest_closed_day(at(2026, 12, 20, 22, 0)) == date(2026, 12, 18)  # Sunday night
    assert latest_closed_day(at(2026, 12, 21, 9, 0)) == date(2026, 12, 18)   # Monday morning


def test_accepts_utc_times():
    utc = datetime.fromisoformat("2026-12-22T07:42:51+00:00")
    assert latest_closed_day(utc) == date(2026, 12, 21)
