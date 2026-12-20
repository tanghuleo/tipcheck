"""Reference detector, version ref-1.0.

A small, transparent rule set so the site runs end to end before the scanner's engine is plugged
in. the scanner's rules (core.py) are now the default; this set stays for comparison. Each rule mirrors a warning sign regulators list for pump-and-dump
schemes: a sudden price jump and volume surge, a small company, a quiet stock beforehand,
and no news to explain the move. It is deliberately simple and is not tuned to past stocks.
"""
from __future__ import annotations

import re
from statistics import median

from .base import Signal, StockContext, Verdict

MATERIAL_WORDS = re.compile(
    r"\b(earnings|revenue|results|quarter|acquir|merger|buyout|tender offer|fda|approval|"
    r"contract|guidance|outlook|partnership|agreement|award)\w*",
    re.IGNORECASE,
)
MATERIAL_8K_ITEMS = {"1.01", "2.01", "2.02", "5.01", "7.01", "8.01"}
NEWS_LOOKBACK_DAYS = 3


def _pct(a: float, b: float) -> float:
    return (a / b - 1.0) if b else 0.0


class ReferenceDetector:
    version = "ref-1.0"

    def score(self, ctx: StockContext) -> Verdict:
        bars = ctx.bars
        today = bars[-1]
        prev = bars[:-1]
        signals: list[Signal] = []

        # 1. One-day price jump
        day_change = _pct(today.close, prev[-1].close) if prev else 0.0
        pts = 0
        if day_change >= 0.15:
            pts = min(25, 5 + int((day_change - 0.15) / 0.85 * 20))
        signals.append(Signal("price_jump", "Price jumped in one day", pts > 0, pts,
                              f"{day_change:+.0%} from the previous close"))

        # 2. Multi-day run-up
        run = _pct(today.close, prev[-5].close) if len(prev) >= 5 else 0.0
        pts = 15 if run >= 1.0 else 10 if run >= 0.4 else 0
        signals.append(Signal("run_up", "Big rise over five days", pts > 0, pts,
                              f"{run:+.0%} over five trading days"))

        # 3. Volume surge against the prior 50 days
        base = [b.volume for b in prev[-50:]]
        rel_vol = today.volume / median(base) if base and median(base) > 0 else 0.0
        pts = 25 if rel_vol >= 25 else 18 if rel_vol >= 10 else 10 if rel_vol >= 5 else 0
        signals.append(Signal("volume_spike", "Trading volume surged", pts > 0, pts,
                              f"{rel_vol:.1f}x its usual daily volume"))

        # 4. Quiet beforehand: small daily moves for the 20 days before the spike
        window = prev[-21:]
        moves = [abs(_pct(b.close, a.close)) for a, b in zip(window, window[1:])]
        quiet = bool(moves) and (sum(moves) / len(moves) < 0.03) and max(moves) < 0.10
        signals.append(Signal("quiet_before", "Stock was quiet before the spike", quiet,
                              10 if quiet else 0,
                              f"average daily move {sum(moves) / len(moves):.1%} in the prior 20 days"
                              if moves else "not enough history"))

        # 5. Small company
        cap = ctx.market_cap
        if cap is None:
            pts, detail = 5, "company size unknown"
        else:
            pts = 15 if cap < 50e6 else 10 if cap < 300e6 else 0
            detail = f"market value about ${cap / 1e6:,.0f} million"
        signals.append(Signal("small_company", "Small company", pts > 0, pts, detail))

        # 6. Low share price
        low = today.close < 5
        signals.append(Signal("low_price", "Share price under $5", low, 5 if low else 0,
                              f"closed at ${today.close:,.2f}"))

        # 7. Traded over the counter
        signals.append(Signal("otc", "Trades over the counter", ctx.otc, 5 if ctx.otc else 0,
                              "OTC stocks file fewer reports" if ctx.otc else "listed on an exchange"))

        # 8. News check
        window_start = ctx.day.toordinal() - NEWS_LOOKBACK_DAYS
        recent = [n for n in ctx.news if window_start <= n.published.toordinal() <= ctx.day.toordinal()]
        explaining = [
            n.title for n in recent
            if MATERIAL_WORDS.search(n.title) or MATERIAL_8K_ITEMS.intersection(n.tags)
        ]
        no_news = not recent
        signals.append(Signal("no_news", "No news or filings explain the move", no_news,
                              15 if no_news else 0,
                              "nothing in the last three days" if no_news
                              else f"{len(recent)} item(s) in the last three days"))

        total = sum(s.points for s in signals)
        if explaining:
            total -= 35
            signals.append(Signal("catalyst", "Real news found", False, -35, explaining[0][:120]))
        total = max(0, min(100, total))
        return Verdict(
            ticker=ctx.ticker, day=ctx.day, score=total, signals=signals,
            news_explains=bool(explaining), explaining_news=explaining[:5],
            version=self.version, pct_change=day_change, rel_volume=rel_vol,
        )


def create_detector() -> ReferenceDetector:
    return ReferenceDetector()
