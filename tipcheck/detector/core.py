"""the scanner's detector, version tc-1.0.

This is the scoring core of the scanner's scanner (`pd_scanner.py`, function `analyze_signals`),
moved into the site so the public record runs on his rules. The weights, cut-offs and
the catalyst keyword list are his. What changed, and why:

Kept from the scanner's scanner
  * Parabolic move (+30 at a 50% day, +20 more at 100%)
  * Volume spike tiers (+20 at 5x, +15 more at 15x, +10 more at 30x)
  * Multi-day run (+10 for 20% in 2 days, +15 for 30% in 3 days, +20 for 50% in 5 days)
  * Volume trend (+10 when the last 2 days run 1.5x the 3 before, +15 when they fade below 0.6x)
  * Pull back from the high (+25 when the price is more than 15% below the day's high).
    the scanner measured this on intraday bars during the session. The site scores after the close,
    so the day's high and close give the same reading.
  * Dormant before the spike (+10), low float (+10), micro cap under $50M (+5)
  * No catalyst (+10, his "ai_no_catalyst" weight). the scanner read Finviz's AI summary for this;
    the site has no Finviz feed, so it fires when the news and SEC filings we do collect
    contain nothing that explains a big move.
  * Catalyst news penalty (-30) using his keyword list, plus SEC 8-K items that report
    material events.
  * His three levels: WATCH 20, PUMP 45, DUMP NOW 70.

Left out on purpose
  * Stock Market Game filters ($3 price, $25M market cap). The site covers every stock.
  * Trade advice: SHORT/LONG, "EOD ACTION" tags, "verify before shorting". The site warns
    people; it does not tell anyone to trade.
  * After-hours change and the bid-wall heuristic. No free source gives these for every
    stock each day, so they can't be measured fairly across the whole market.
  * Hand-tuned exceptions for single tickers.

Fixed
  * Relative volume. The scanner divided today's volume by a one-year average that
    included today and called it a 30-day average. Here it is today against the average
    of the 30 trading days before today.
  * Dormant check. The scanner compared the pre-spike average with an average that
    included almost the same days, so it could almost never fire. Here "dormant" means
    the 20 trading days before the run began were quiet (average daily move under 3%,
    no day over 10%) and traded under a tenth of today's volume.
  * News-driven moves. the scanner's own comment says news-driven moves shouldn't reach PUMP,
    but a -30 penalty still let big news days through. Real news now caps the score just
    under the flag line, so those stocks show "Some warning signs" at most.
  * Keyword matching. "ipo" matched "tipoff" and "deal" matched "dealer". Keywords now
    have to start a word.

Scores. the scanner's raw points can reach about 215. The site shows 0 to 100 with a warning at
35 and a flag at 60, so the raw score is mapped piece by piece so that his levels land on
the site's: WATCH 20 -> 35, PUMP 45 -> 60, DUMP NOW 70 -> 80, and 120 or more -> 100.
The raw score and his level name are kept in the signal details for the record.
"""
from __future__ import annotations

import re
from statistics import mean

from .base import FLAG_THRESHOLD, Signal, StockContext, Verdict

# the scanner's weights (pd_scanner.py SIGNAL_WEIGHTS), minus the ones with no data source.
W = {
    "parabolic_move": 30,
    "extreme_move": 20,
    "volume_spike": 20,
    "extreme_volume": 15,
    "volume_30x": 10,
    "thin_history": 10,
    "low_float": 10,
    "micro_cap": 5,
    "no_catalyst": 10,
    "pullback": 25,
    "gain_2d": 10,
    "gain_3d": 15,
    "gain_5d": 20,
    "vol_accel": 10,
    "vol_fade": 15,
}
CATALYST_PENALTY = 30
LEVELS = {"DUMP NOW": 70, "PUMP": 45, "WATCH": 20}

# the scanner's CATALYST_KW, matched at the start of a word.
CATALYST_KW = (
    "earnings", "revenue", "acqui", "merger", "buyout", "takeover",
    "upgrade", "downgrade", "guidance", "fda", "approval", "contract",
    "dividend", "buyback", "offering", "ipo", "spinoff", "deal",
    "partnership", "beat", "raises", "raised",
)
CATALYST_RE = re.compile(r"\b(?:" + "|".join(CATALYST_KW) + ")", re.IGNORECASE)
MATERIAL_8K_ITEMS = {"1.01", "2.01", "2.02", "5.01", "7.01", "8.01"}
NEWS_LOOKBACK_DAYS = 7

# Raw points -> site score. the scanner's levels land on the site's thresholds.
_MAP = [(0, 0), (20, 35), (45, 60), (70, 80), (120, 100)]


def to_site_score(raw: int) -> int:
    if raw <= 0:
        return 0
    for (x0, y0), (x1, y1) in zip(_MAP, _MAP[1:]):
        if raw <= x1:
            return round(y0 + (raw - x0) * (y1 - y0) / (x1 - x0))
    return 100


def raw_level(raw: int) -> str:
    for name, cut in sorted(LEVELS.items(), key=lambda kv: -kv[1]):
        if raw >= cut:
            return name
    return "below WATCH"


def _pct(a: float, b: float) -> float:
    return (a / b - 1.0) if b else 0.0


class CoreDetector:
    version = "tc-1.0"

    def score(self, ctx: StockContext) -> Verdict:
        bars = ctx.bars
        today = bars[-1]
        prev = bars[:-1]
        closes = [b.close for b in bars]
        vols = [b.volume for b in bars]
        sig: list[Signal] = []
        raw = 0

        def add(key: str, label: str, pts: int, detail: str) -> None:
            nonlocal raw
            raw += pts
            sig.append(Signal(key, label, pts > 0, pts, detail))

        # Price move today
        chg = _pct(today.close, prev[-1].close) if prev else 0.0
        pts = (W["parabolic_move"] if chg >= 0.5 else 0) + (W["extreme_move"] if chg >= 1.0 else 0)
        add("parabolic_move", "Price shot up in one day", pts, f"{chg:+.0%} from the previous close")

        # Volume against the 30 trading days before today
        base = vols[-31:-1]
        avg30 = mean(base) if base else 0.0
        rel_vol = today.volume / avg30 if avg30 > 0 else 0.0
        pts = ((W["volume_spike"] if rel_vol >= 5 else 0) + (W["extreme_volume"] if rel_vol >= 15 else 0)
               + (W["volume_30x"] if rel_vol >= 30 else 0))
        add("volume_spike", "Trading volume surged", pts, f"{rel_vol:.1f}x its 30-day average")

        # Multi-day run
        def gain(n: int) -> float:
            return _pct(closes[-1], closes[-1 - n]) if len(closes) > n else 0.0
        g2, g3, g5 = gain(2), gain(3), gain(5)
        pts = ((W["gain_2d"] if g2 >= 0.2 else 0) + (W["gain_3d"] if g3 >= 0.3 else 0)
               + (W["gain_5d"] if g5 >= 0.5 else 0))
        add("run_up", "Big run over several days", pts,
            f"{g2:+.0%} over 2 days, {g3:+.0%} over 3, {g5:+.0%} over 5")

        # Volume trend: last 2 days against the 3 before
        trend = 1.0
        if len(vols) >= 5 and mean(vols[-5:-2]) > 0:
            trend = mean(vols[-2:]) / mean(vols[-5:-2])
        if trend >= 1.5:
            add("volume_trend", "Buying is speeding up", W["vol_accel"],
                f"last 2 days traded {trend:.1f}x the 3 before")
        elif 0 < trend < 0.6:
            add("volume_trend", "Buying is drying up", W["vol_fade"],
                f"last 2 days traded {trend:.1f}x the 3 before")
        else:
            add("volume_trend", "Volume trend", 0, f"last 2 days traded {trend:.1f}x the 3 before")

        # Pull back from the day's high
        off_high = (today.high - today.close) / today.high if today.high > 0 else 0.0
        add("pullback", "Closed far below the day's high", W["pullback"] if off_high > 0.15 else 0,
            f"closed {off_high:.0%} under the high of ${today.high:,.2f}")

        # Dormant before the run: the 20 days before the last 5 were quiet and thin
        window = bars[-26:-5]
        dormant, detail = False, "not enough history"
        if len(window) >= 11:
            moves = [abs(_pct(b.close, a.close)) for a, b in zip(window, window[1:])]
            avg_move = mean(moves)
            thin = mean(b.volume for b in window) < today.volume * 0.1
            dormant = avg_move < 0.03 and max(moves) < 0.10 and thin
            detail = f"average daily move {avg_move:.1%} and {'thin' if thin else 'normal'} trading before the run"
        add("dormant", "Stock was dormant before the spike", W["thin_history"] if dormant else 0, detail)

        # Low float (shares outstanding stands in for float)
        shares = ctx.shares_outstanding or 0
        add("low_float", "Few shares available", W["low_float"] if 0 < shares < 10_000_000 else 0,
            f"about {shares / 1e6:,.1f} million shares" if shares else "share count unknown")

        # Micro cap
        cap = ctx.market_cap or 0
        add("micro_cap", "Tiny company", W["micro_cap"] if 0 < cap < 50_000_000 else 0,
            f"market value about ${cap / 1e6:,.0f} million" if cap else "company size unknown")

        # News: anything in the last 7 days that explains the move?
        lo = ctx.day.toordinal() - NEWS_LOOKBACK_DAYS
        recent = [n for n in ctx.news if lo <= n.published.toordinal() <= ctx.day.toordinal()]
        explaining = [n.title for n in recent
                      if CATALYST_RE.search(n.title) or MATERIAL_8K_ITEMS.intersection(n.tags)]
        big_move = rel_vol >= 5 or chg >= 0.2
        no_catalyst = big_move and not explaining
        add("no_news", "No news explains the move", W["no_catalyst"] if no_catalyst else 0,
            "nothing in the last 7 days" if not recent
            else f"{len(recent)} item(s) in the last 7 days, none about earnings, deals or approvals"
            if not explaining else f"{len(explaining)} item(s) could explain it")

        if explaining:
            raw = max(0, raw - CATALYST_PENALTY)
            sig.append(Signal("catalyst", "Real news found", False, -CATALYST_PENALTY,
                              explaining[0][:120]))

        score = to_site_score(raw)
        if explaining:
            # the scanner's comment on the penalty: news-driven moves shouldn't reach PUMP status.
            # A -30 alone still let big news days through, so real news caps the score
            # just under the flag line. The stock can still show "Some warning signs".
            score = min(score, FLAG_THRESHOLD - 1)
        sig.append(Signal("raw_points", "Raw score", False, 0, f"{raw} points ({raw_level(raw)})"))
        return Verdict(
            ticker=ctx.ticker, day=ctx.day, score=score, signals=sig,
            news_explains=bool(explaining), explaining_news=explaining[:5],
            version=self.version, pct_change=chg, rel_volume=rel_vol,
        )


def create_detector() -> CoreDetector:
    return CoreDetector()
