"""The ramp-1 rule fires on a slow climb on light trading, and not otherwise."""
from datetime import date, timedelta

from tipcheck.data.base import Bar
from tipcheck.ramp_test import UNKNOWN_AGE_MARGIN, triggers


def series(closes, volume=100_000):
    d0 = date(2026, 1, 1)
    return [Bar(ticker="X", date=d0 + timedelta(days=i), open=c, high=c, low=c, close=c, volume=volume)
            for i, c in enumerate(closes)]


FLAT = [2.0] * 20
RAMP = FLAT + [2.0 * 1.06 ** k for k in range(1, 16)]  # +6% a day for 15 days: about 2.4x


def test_fires_on_a_slow_climb_on_light_trading():
    hits = triggers(series(RAMP), UNKNOWN_AGE_MARGIN)
    assert hits and hits[0] >= 20


def test_needs_light_trading_a_known_age_and_a_real_climb():
    assert triggers(series(RAMP, volume=5_000_000), UNKNOWN_AGE_MARGIN) == []  # heavy trading
    assert triggers(series(RAMP), 0) == []  # listing date unknown
    assert triggers(series(FLAT + [2.0 * 1.02 ** k for k in range(1, 16)]), UNKNOWN_AGE_MARGIN) == []  # +35% only


def test_ignores_stocks_under_a_dollar_and_old_listings():
    assert triggers(series([c / 10 for c in RAMP]), UNKNOWN_AGE_MARGIN) == []
    assert triggers(series([2.0] * 260 + RAMP[20:]), UNKNOWN_AGE_MARGIN) == []


def test_forum_leads_are_scored_against_their_own_collapse():
    from tipcheck.ramp_leads import score_lead
    start = date(2025, 12, 1)
    crash = RAMP + [RAMP[-1] * 0.3] * 5
    assert score_lead(series(crash), start) == "caught"
    assert score_lead(series(FLAT * 2 + [0.9] * 5), start) == "missed"
    assert score_lead(series(RAMP), start) == "no collapse"
    assert score_lead(series(crash), date(2026, 1, 1)) == "age unknown"
    assert score_lead([], start) == "no prices"
