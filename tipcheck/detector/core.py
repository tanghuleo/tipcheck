"""The TipChecker detector, version tc-1.3.

This is the scoring core of the original scanner (`pd_scanner.py`, function `analyze_signals`),
moved into the site so the public record runs on the same rules. The weights, cut-offs and
the catalyst keyword list come from it. What changed, and why:

Kept from the original scanner
  * Parabolic move (+30 at a 50% day, +20 more at 100%)
  * Volume spike tiers (+20 at 5x, +15 more at 15x, +10 more at 30x)
  * Multi-day run (+10 for 20% in 2 days, +15 for 30% in 3 days, +20 for 50% in 5 days)
  * Volume trend (+10 when the last 2 days run 1.5x the 3 before, +15 when they fade below 0.6x)
  * Pull back from the high (+25 when the price is more than 15% below the day's high).
    The scanner measured this on intraday bars during the session. The site scores after the close,
    so the day's high and close give the same reading.
  * Dormant before the spike (+10), low float (+10), micro cap under $50M (+5)
  * No catalyst (+10, the scanner's "ai_no_catalyst" weight). The scanner read Finviz's AI summary for this;
    the site has no Finviz feed, so it fires when the news and SEC filings we do collect
    contain nothing that explains a big move.
  * Catalyst news penalty (-30) using the scanner's keyword list, plus SEC 8-K items that report
    material events.
  * The scanner's three levels: WATCH 20, PUMP 45, DUMP NOW 70.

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
  * News-driven moves. The scanner's own comment says news-driven moves shouldn't reach PUMP,
    but a -30 penalty still let big news days through. Real news now caps the score just
    under the flag line, so those stocks show "Some warning signs" at most.
  * Keyword matching. "ipo" matched "tipoff" and "deal" matched "dealer". Keywords now
    have to start a word.

Changed in tc-1.1 (December 21, 2026, after the first live scan)
  The first live night (December 18) flagged 28 of 17,091 stocks, far more than real
  pump-and-dump activity. Reading the 28 showed three kinds of false alarm, so 1.1 adds
  three gates. The scanner's points are unchanged; the gates only decide whether a score may
  cross the flag line.
  * Common stock only. Warrants, rights, units, preferred shares and funds swing hard by
    design and are not what promoters push. They score 0. The type comes from Massive;
    if it is missing, Nasdaq's fifth-letter code (W, R, U) is used.
  * No volume surge, no flag. A pump needs a crowd of new buyers, so a flag needs
    trading at least 5 times the 30-day average. Without it the score stops just under
    the flag line. (13 of the 28 had no surge: steady climbs that only added up small signs.)
  * Small companies only. Pumps target tiny companies that are cheap to move. A stock
    worth more than $300 million can show warning signs but is not flagged.
  The 1.0 record (one day) stays in the ledger under its own version.

Changed in tc-1.2 (December 21, 2026, after a hand review of the 8 stocks 1.1 flagged on
December 18 against FINRA's and the FBI's lists of pump-and-dump signs)
  Four looked like real pump patterns, one was a bounce after a crash, and three had real
  news the check missed (half-year results, a mine permit, a buyout). So:
  * More news words: "results", "permit", "definitive agreement", "tender offer". SEC merger
    proxies and tender offer filings (DEFM14A, PREM14A, SC TO-T, SC 14D9) also count as
    real news.
  * Two new warning signs, both on FINRA's list and both present in all four pump
    patterns: a reverse split in the past year (+10) and an SEC filing to sell new shares
    in the past 120 days (+10). These are the site's additions, not the scanner's.
  * Bounce after a crash. A stock that fell 60% or more in the two weeks before today
    and then jumps is rebounding, not being run up. It is held just under the flag line.
  * If a news source fails to answer, the stock is held just under the flag line: "no
    news" can't be claimed when the news wasn't read.
  * Every headline and filing the news check read is saved with the score, so a later
    review can see exactly why news did or didn't count.

Changed in tc-1.3 (December 21, 2026, after rescanning December 18 with 1.2)
  The saved headlines showed why 1.2 still flagged TKLF and FFBW: Massive's free news feed
  had no headlines for them at all. And PZG was cleared for the wrong reason: "Voting
  Results of its Annual General Meeting" matched "results". So:
  * A second news source, Yahoo Finance's free headline feed, which had both missing
    stories. If it fails, the failure is recorded but the flag is not held back.
  * "Results" no longer counts in "voting results" or "results of the annual meeting".
  * The bounce rule now needs the stock to be far below where it was a month ago too.
    1.2 held back WFF, which had spiked on December 7, sold new shares into the spike and
    fallen back: that is a repeat pump, not a rebound after a real collapse.

Scores. The raw points can reach about 215. The site shows 0 to 100 with a warning at
35 and a flag at 60, so the raw score is mapped piece by piece so that the scanner's levels land on
the site's: WATCH 20 -> 35, PUMP 45 -> 60, DUMP NOW 70 -> 80, and 120 or more -> 100.
The raw score and the scanner's level name are kept in the signal details for the record.
"""
from __future__ import annotations

import re
from statistics import mean

from .base import FLAG_THRESHOLD, Signal, StockContext, Verdict

# The scanner's weights (pd_scanner.py SIGNAL_WEIGHTS), minus the ones with no data source.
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

# tc-1.1 gates (see the docstring)
COMMON_TYPES = {"CS", "ADRC", "OS", "NYRS", "GDR"}  # common shares, incl. ADRs and foreign ordinary
FLAG_MIN_REL_VOLUME = 5.0
FLAG_MAX_MARKET_CAP = 300_000_000
_NASDAQ_DERIVATIVE = re.compile(r"^[A-Z]{4}[WRU]$|^[A-Z]{1,4}(?:\.?WS|\.W|\.U|\.R)$")

# The scanner's CATALYST_KW, matched at the start of a word.
CATALYST_KW = (
    "earnings", "revenue", "acqui", "merger", "buyout", "takeover",
    "upgrade", "downgrade", "guidance", "fda", "approval", "contract",
    "dividend", "buyback", "offering", "ipo", "spinoff", "deal",
    "partnership", "beat", "raises", "raised",
    # tc-1.2: words the December 18 review found missing
    r"(?<!voting )results(?! of (?:the |its )?(?:\d{4} )?annual)", "permit",
    "definitive agreement", "tender offer",
)
CATALYST_RE = re.compile(r"\b(?:" + "|".join(CATALYST_KW) + ")", re.IGNORECASE)
MATERIAL_8K_ITEMS = {"1.01", "2.01", "2.02", "5.01", "7.01", "8.01"}
DEAL_FORMS = {"DEFM14A", "PREM14A", "SC TO-T", "SC 14D9"}
NEWS_LOOKBACK_DAYS = 7

# tc-1.2 additions (not the scanner's weights)
W_REVERSE_SPLIT = 10
W_SHARE_SALE = 10
REVERSE_SPLIT_DAYS = 365
SHARE_SALE_DAYS = 120
CRASH_LOOKBACK = 10   # trading days before today
CRASH_DROP = 0.60     # fell this much from the high close in that window
CRASH_MONTH = 20      # ... and from the close this many trading days before today

# Raw points -> site score. The scanner's levels land on the site's thresholds.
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


def is_common_stock(ticker: str, security_type: str | None) -> bool:
    if security_type:
        return security_type.upper() in COMMON_TYPES
    return not _NASDAQ_DERIVATIVE.match(ticker)


def _pct(a: float, b: float) -> float:
    return (a / b - 1.0) if b else 0.0


class CoreDetector:
    version = "tc-1.3"

    def score(self, ctx: StockContext) -> Verdict:
        if not is_common_stock(ctx.ticker, ctx.security_type):
            kind = (ctx.security_type or "warrant, right or unit").lower()
            return Verdict(
                ticker=ctx.ticker, day=ctx.day, score=0,
                signals=[Signal("not_common", "Not a common stock", False, 0,
                                f"skipped: {kind}; only common shares are scored")],
                news_explains=False, explaining_news=[], version=self.version,
                pct_change=_pct(ctx.bars[-1].close, ctx.bars[-2].close) if len(ctx.bars) > 1 else 0.0,
                rel_volume=0.0,
            )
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

        # tc-1.2: issuer warning signs from FINRA's list
        if ctx.reverse_split_known:
            rs = ctx.reverse_split
            hit = rs is not None and 0 <= (ctx.day - rs).days <= REVERSE_SPLIT_DAYS
            add("reverse_split", "Reverse split in the past year", W_REVERSE_SPLIT if hit else 0,
                f"reverse split on {rs:%B %-d, %Y}" if hit else "none in the past year")
        if ctx.share_sales is not None:
            lo_s = ctx.day.toordinal() - SHARE_SALE_DAYS
            sales = sorted((n for n in ctx.share_sales
                            if lo_s <= n.published.toordinal() <= ctx.day.toordinal()),
                           key=lambda n: n.published, reverse=True)
            add("share_sale", "Filed to sell new shares", W_SHARE_SALE if sales else 0,
                f"{len(sales)} filing(s) in the past {SHARE_SALE_DAYS} days, latest "
                f"{sales[0].tags[0] if sales[0].tags else 'filing'} on {sales[0].published:%B %-d}"
                if sales else f"none in the past {SHARE_SALE_DAYS} days")

        # News: anything in the last 7 days that explains the move?
        lo = ctx.day.toordinal() - NEWS_LOOKBACK_DAYS
        errors = [n for n in ctx.news if n.kind == "error"]
        failed = [n for n in errors if "optional" not in n.tags]  # a main source failed
        recent = [n for n in ctx.news
                  if n.kind != "error" and lo <= n.published.toordinal() <= ctx.day.toordinal()]

        def counts(n) -> bool:
            return bool(CATALYST_RE.search(n.title) or MATERIAL_8K_ITEMS.intersection(n.tags)
                        or DEAL_FORMS.intersection(n.tags))
        explaining = [n.title for n in recent if counts(n)]
        news_seen = [{"date": n.published.isoformat(), "source": n.source, "title": n.title[:200],
                      "counts": counts(n)}
                     for n in sorted(recent, key=lambda n: (n.published, n.title))][:20]
        big_move = rel_vol >= 5 or chg >= 0.2
        no_catalyst = big_move and not explaining and not failed
        add("no_news", "No news explains the move", W["no_catalyst"] if no_catalyst else 0,
            f"a news source did not answer ({failed[0].source})" if failed and not explaining
            else "nothing in the last 7 days" if not recent
            else f"{len(recent)} item(s) in the last 7 days, none about earnings, deals or approvals"
            if not explaining else f"{len(explaining)} item(s) could explain it")

        if explaining:
            raw = max(0, raw - CATALYST_PENALTY)
            sig.append(Signal("catalyst", "Real news found", False, -CATALYST_PENALTY,
                              explaining[0][:120]))

        score = to_site_score(raw)
        if explaining:
            # The scanner's comment on the penalty: news-driven moves shouldn't reach PUMP status.
            # A -30 alone still let big news days through, so real news caps the score
            # just under the flag line. The stock can still show "Some warning signs".
            score = min(score, FLAG_THRESHOLD - 1)

        # tc-1.1 gates: a flag needs a volume surge and a small company.
        if score >= FLAG_THRESHOLD:
            held = []
            if rel_vol < FLAG_MIN_REL_VOLUME:
                held.append(f"volume {rel_vol:.1f}x is under the {FLAG_MIN_REL_VOLUME:.0f}x a flag needs")
            if ctx.market_cap and ctx.market_cap > FLAG_MAX_MARKET_CAP:
                held.append(f"company worth about ${ctx.market_cap / 1e6:,.0f} million, over the "
                            f"${FLAG_MAX_MARKET_CAP / 1e6:,.0f} million limit")
            # tc-1.2: a jump right after a crash is a rebound, not a run-up
            window_c = closes[-1 - CRASH_LOOKBACK:-1]
            if len(window_c) >= 2 and max(window_c) > 0 and len(closes) > CRASH_MONTH:
                drop = 1 - window_c[-1] / max(window_c)
                month_drop = 1 - window_c[-1] / closes[-1 - CRASH_MONTH] if closes[-1 - CRASH_MONTH] else 0
                if drop >= CRASH_DROP and month_drop >= CRASH_DROP:
                    held.append(f"fell {drop:.0%} in the {CRASH_LOOKBACK} trading days before, "
                                "so this looks like a bounce after a crash")
            if failed and not explaining:
                held.append("a news source did not answer, so news couldn't be ruled out")
            if held:
                score = FLAG_THRESHOLD - 1
                sig.append(Signal("gate", "Held below the flag line", False, 0, "; ".join(held)))
        sig.append(Signal("raw_points", "Raw score", False, 0, f"{raw} points ({raw_level(raw)})"))
        return Verdict(
            ticker=ctx.ticker, day=ctx.day, score=score, signals=sig,
            news_explains=bool(explaining), explaining_news=explaining[:5],
            version=self.version, pct_change=chg, rel_volume=rel_vol,
            news_seen=news_seen, news_checked=not errors,
        )


def create_detector() -> CoreDetector:
    return CoreDetector()
