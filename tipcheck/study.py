"""Historical test of the frozen detector on stocks that regulators named as pump-and-dumps.

For each case in study_cases.CASES:

1. Download the stock's daily prices (one call; delisted stocks included).
2. Replay every trading day in the 180 days before the regulator's action. On each day the
   stock passes the published candidate screen, score it with the frozen detector, using
   only what was public that day: prices up to that day, news and filings dated up to that
   day, and the company's size as of that day.
3. Find the collapse in the prices: the first close at half the peak or lower, or a one-day
   fall of 40% or more, after the peak.
4. Record the first warning (score 35+) and first flag (60+) before the collapse and before
   the regulator acted, and how many trading days of notice each gave.

Then, for false alarms, score a random sample of ordinary price spikes from the nightly
scan's database the same way and see how often the detector warns on stocks that did not
go on to halve.
"""
from __future__ import annotations

import json
import random
import tempfile
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from sqlalchemy.engine import Connection

from . import db, store
from .data.base import Bar, NewsItem, TickerInfo
from .detector.base import FLAG_THRESHOLD, WARN_THRESHOLD, Detector
from .scan import SCREEN, build_context, screen

LOOKBACK_DAYS = 180       # calendar days replayed before the regulator's action
HISTORY_PAD_DAYS = 200    # extra price history before that, for volume baselines
AFTER_DAYS = 60           # calendar days after the action to look for the collapse
HALVED = 0.5
ONE_DAY_CRASH = -0.40
OUTCOME_DAYS = 30         # trading days used to judge a control spike
PLAN_HISTORY_DAYS = 728   # Massive's free plan keeps two years of prices


class StudyData:
    """Massive and SEC EDGAR, limited to what was public on each day.

    Yahoo headlines are left out because the feed only has current stories. Company size is
    looked up as of the day being scored, and SEC filings are found through the company's
    CIK from Massive, which still works after a stock is delisted."""

    name = "Massive (point in time)"

    def __init__(self, massive, splits: dict[str, list[date]] | None = None) -> None:  # noqa: ANN001
        self.m = massive
        self.m.yahoo = None
        self.edgar = massive.edgar
        self._info: dict[tuple[str, str], TickerInfo | None] = {}
        self._splits = splits
        self.closes: dict[tuple[str, date], float] = {}

    # Prices -------------------------------------------------------------------------
    def daily_bars(self, ticker: str, start: date, end: date) -> list[Bar]:
        data = self.m._get(
            f"/v2/aggs/ticker/{ticker}/range/1/day/{start.isoformat()}/{end.isoformat()}",
            {"adjusted": "true", "sort": "asc", "limit": 50000},
        )
        out = []
        for r in data.get("results") or []:
            d = datetime.fromtimestamp(r["t"] / 1000, tz=timezone.utc).date()
            out.append(Bar(ticker=ticker, date=d, open=float(r["o"]), high=float(r["h"]),
                           low=float(r["l"]), close=float(r["c"]), volume=float(r.get("v") or 0)))
        for b in out:
            self.closes[(ticker, b.date)] = b.close
        return out

    # Company size and identity, as of a day ----------------------------------------
    def info_on(self, ticker: str, day: date) -> TickerInfo | None:
        week = f"{day.isocalendar().year}-{day.isocalendar().week}"
        key = (ticker, week)
        if key not in self._info:
            try:
                r = self.m._get(f"/v3/reference/tickers/{ticker}", {"date": day.isoformat()}).get("results") or {}
            except Exception:  # noqa: BLE001  unknown on that date
                r = {}
            if not r:
                self._info[key] = None
            else:
                shares = r.get("share_class_shares_outstanding") or r.get("weighted_shares_outstanding")
                cik = r.get("cik")
                if cik and self.edgar is not None:
                    self.edgar.cik_map()[ticker.upper()] = str(cik).zfill(10)
                self._info[key] = TickerInfo(
                    ticker=ticker, name=r.get("name"), market_cap=r.get("market_cap"),
                    shares_outstanding=shares, cik=cik, exchange=r.get("primary_exchange"),
                    security_type=r.get("type"),
                )
        info = self._info[key]
        if info and info.shares_outstanding and (ticker, day) in self.closes:
            # Size on the day itself, not on the day Massive measured it.
            return replace(info, market_cap=info.shares_outstanding * self.closes[(ticker, day)])
        return info

    def ticker_info(self, ticker: str) -> TickerInfo | None:  # not used in the study
        return None

    def grouped_daily(self, day: date) -> list[Bar]:  # not used in the study
        return []

    def news(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        return self.m.news(ticker, start, end)

    def share_sales(self, ticker: str, start: date, end: date) -> list[NewsItem]:
        return self.m.share_sales(ticker, start, end)

    def reverse_splits(self, start: date, end: date) -> dict[str, date]:
        if self._splits is None:
            raise RuntimeError("split history not loaded")
        out = {}
        for t, days in self._splits.items():
            hits = [d for d in days if start <= d <= end]
            if hits:
                out[t] = max(hits)
        return out


def without_prices(x):  # noqa: ANN001, ANN201
    """The study's results file is public, and the data plan doesn't allow publishing prices."""
    if isinstance(x, dict):
        return {k: without_prices(v) for k, v in x.items() if k not in ("close", "peak_close")}
    return [without_prices(v) for v in x] if isinstance(x, list) else x


def load_splits(massive, start: date, end: date) -> dict[str, list[date]]:  # noqa: ANN001
    """Every reverse split in the window, market-wide, in a few calls."""
    out: dict[str, list[date]] = {}
    data = massive._get("/stocks/v1/splits", {
        "adjustment_type": "reverse_split",
        "execution_date.gte": start.isoformat(), "execution_date.lte": end.isoformat(),
        "limit": 5000,
    })
    for _ in range(20):
        for r in data.get("results") or []:
            try:
                out.setdefault(r["ticker"].upper(), []).append(date.fromisoformat(r["execution_date"]))
            except (KeyError, TypeError, ValueError):
                continue
        nxt = data.get("next_url")
        if not nxt:
            break
        data = massive._get(nxt)
    return out


# ---------------------------------------------------------------------------------------
@dataclass
class Collapse:
    peak_day: date | None
    peak_close: float | None
    day: date | None
    how: str


def find_collapse(bars: list[Bar], ref: date) -> Collapse:
    """The peak in the run-up and the first day after it that the stock halved or fell 40%+."""
    window = [b for b in bars if ref - timedelta(days=LOOKBACK_DAYS) <= b.date <= ref + timedelta(days=10)]
    if not window:
        return Collapse(None, None, None, "no prices")
    peak = max(window, key=lambda b: b.close)
    after = [b for b in bars if peak.date < b.date <= ref + timedelta(days=AFTER_DAYS)]
    prev = peak.close
    for b in after:
        if b.close <= peak.close * HALVED:
            return Collapse(peak.date, peak.close, b.date, f"closed at {b.close / peak.close:.0%} of the peak")
        if prev > 0 and b.close / prev - 1 <= ONE_DAY_CRASH:
            return Collapse(peak.date, peak.close, b.date, f"fell {b.close / prev - 1:.0%} in one day")
        prev = b.close
    if not after:
        return Collapse(peak.date, peak.close, None, "no trading after the peak (suspended)")
    return Collapse(peak.date, peak.close, None, "did not halve within the window")


def _fresh_conn(tmpdir: Path, name: str):  # noqa: ANN202
    eng = db.get_engine(f"sqlite:///{tmpdir / (name + '.db')}")
    return eng


def run_case(case: dict, md, detector: Detector, tmpdir: Path) -> dict:  # noqa: ANN001
    ref = date.fromisoformat(case["ref"])
    start = max(ref - timedelta(days=LOOKBACK_DAYS + HISTORY_PAD_DAYS),
                date.today() - timedelta(days=PLAN_HISTORY_DAYS))
    end = min(ref + timedelta(days=AFTER_DAYS), date.today())
    ticker, bars = case["ticker"], []
    for t in [case["ticker"], *case.get("alt", [])]:
        bars = md.daily_bars(t, start, end)
        if bars:
            ticker = t
            break
    out = {**case, "ticker_used": ticker, "bars": len(bars),
           "first_bar": bars[0].date.isoformat() if bars else None, "days": []}
    if not bars:
        out["status"] = "no prices"
        return out

    col = find_collapse(bars, ref)
    out["collapse"] = {"peak_day": col.peak_day and col.peak_day.isoformat(),
                       "peak_close": col.peak_close, "day": col.day and col.day.isoformat(),
                       "how": col.how}
    deadline = min(d for d in [ref, col.day] if d is not None)

    eng = _fresh_conn(tmpdir, ticker)
    first_day = ref - timedelta(days=LOOKBACK_DAYS)
    young_spikes = 0
    with eng.begin() as conn:
        conn.execute(db.bars.insert(), [
            {"ticker": b.ticker, "date": b.date, "open": b.open, "high": b.high, "low": b.low,
             "close": b.close, "volume": b.volume, "otc": False} for b in bars])
        days = [b.date for b in bars if first_day <= b.date <= deadline]
        for i, b in enumerate(bars):
            if b.date not in days or i == 0:
                continue
            spiked = bars[i - 1].close > 0 and b.close / bars[i - 1].close - 1 >= SCREEN["min_day_change"]
            if spiked and i + 1 < SCREEN["min_history_days"]:
                young_spikes += 1
            if ticker not in screen(conn, b.date):
                continue
            splits = md.reverse_splits(b.date - timedelta(days=365), b.date)
            ctx = build_context(conn, md, ticker, b.date, splits=splits)
            if ctx is None:
                continue
            v = detector.score(ctx)
            out["days"].append({
                "date": b.date.isoformat(), "close": b.close, "pct_change": round(v.pct_change or 0, 4),
                "score": v.score, "level": v.level,
                "signals": sorted(s.key for s in v.signals if s.fired),
                "news_explains": v.news_explains, "news_checked": v.news_checked,
                "market_cap": ctx.market_cap,
            })
    eng.dispose()

    out["young_spikes"] = young_spikes
    out["biggest_up_days"] = biggest_up_days(bars, first_day, deadline)
    trade_days = [b.date for b in bars]
    idx = {d: i for i, d in enumerate(trade_days)}

    def first(threshold: int) -> dict | None:
        for d in out["days"]:
            day = date.fromisoformat(d["date"])
            if d["score"] >= threshold and day <= deadline and (col.day is None or day < col.day):
                info = {"date": d["date"], "score": d["score"], "close": d["close"]}
                if col.day is not None:
                    info["trading_days_before_collapse"] = idx[col.day] - idx[day]
                ref_i = max(i for i, t in enumerate(trade_days) if t <= ref)
                info["trading_days_before_action"] = ref_i - idx[day]
                if col.peak_day:
                    info["before_peak"] = day < col.peak_day
                    info["close_vs_peak"] = round(d["close"] / col.peak_close, 3) if col.peak_close else None
                after = [b.close for b in bars if b.date > max(deadline, day)]
                if after:
                    info["last_close_vs_warning"] = round(after[-1] / d["close"], 3)
                return info
        return None

    out["first_warning"] = first(WARN_THRESHOLD)
    out["first_flag"] = first(FLAG_THRESHOLD)
    clamped = start > ref - timedelta(days=LOOKBACK_DAYS + HISTORY_PAD_DAYS)
    out["data_limited"] = clamped and (bars[0].date - start).days < 7
    if out["days"]:
        out["status"] = "scored"
    elif young_spikes and out["data_limited"]:
        out["status"] = "not testable: the free plan's two years of prices start too close to the run-up"
    elif young_spikes:
        out["status"] = "spiked only in its first 30 trading days (the screen needs 30 days of history)"
    else:
        out["status"] = "never passed the candidate screen"
    return out


def biggest_up_days(bars: list[Bar], start: date, end: date, n: int = 3) -> list[dict]:
    """The stock's largest one-day gains in the window, and which screen rules each failed.
    Shows why a case that was never scored slipped past the candidate screen."""
    rows = []
    for i in range(1, len(bars)):
        b, p = bars[i], bars[i - 1]
        if not (start <= b.date <= end) or p.close <= 0:
            continue
        prior = [x.volume for x in bars[max(0, i - SCREEN["rel_volume_lookback"]):i]]
        base = median(prior) if prior else 0
        rel = b.volume / base if base > 0 else None
        failed = []
        if b.close / p.close - 1 < SCREEN["min_day_change"]:
            failed.append("rise under 20%")
        if rel is None or rel < SCREEN["min_rel_volume"]:
            failed.append("volume under 3x normal")
        if b.close < SCREEN["min_close"] or b.close * b.volume < SCREEN["min_dollar_volume"]:
            failed.append("too little trading")
        if i + 1 < SCREEN["min_history_days"]:
            failed.append("under 30 days of history")
        rows.append({"date": b.date.isoformat(), "pct_change": round(b.close / p.close - 1, 3),
                     "rel_volume": round(rel, 1) if rel else None, "history_days": i + 1,
                     "failed": failed})
    return sorted(rows, key=lambda r: -r["pct_change"])[:n]


# ---------------------------------------------------------------------------------------
def control_sample(conn: Connection, md, detector: Detector, n: int, exclude: set[str],  # noqa: ANN001
                   seed: int = 1) -> dict:
    """Score a random sample of ordinary spikes from the scan database, point in time, and
    see what each did over the next 30 trading days."""
    days = store.trading_days(conn)
    usable = days[SCREEN["rel_volume_lookback"] + 1: len(days) - OUTCOME_DAYS]
    pool = []
    for d in usable:
        pool.extend((t, d) for t in screen(conn, d) if t not in exclude)
    rng = random.Random(seed)
    sample = rng.sample(pool, min(n, len(pool)))
    rows = []
    for t, d in sorted(sample, key=lambda x: (x[1], x[0])):
        hist = store.history(conn, t, d, 2)
        if hist:
            md.closes[(t, d)] = hist[-1].close
        splits = md.reverse_splits(d - timedelta(days=365), d)
        ctx = build_context(conn, md, t, d, splits=splits)
        if ctx is None:
            continue
        v = detector.score(ctx)
        after = store.bars_after(conn, t, d, OUTCOME_DAYS)
        close0 = ctx.today.close
        low = min((b.close for b in after), default=close0)
        last = after[-1].close if after else close0
        rows.append({"ticker": t, "date": d.isoformat(), "score": v.score, "level": v.level,
                     "halved": low <= close0 * HALVED, "ret_30": round(last / close0 - 1, 4)})
    return {"pool": len(pool), "rows": rows, "first_day": usable[0].isoformat() if usable else None,
            "last_day": usable[-1].isoformat() if usable else None}


def summarize(cases: list[dict], control: dict | None) -> dict:
    # A case is left out only when it has no prices or its prices start too close to the run-up
    # to test. Cases whose two years of prices merely start early are kept: a warning or a miss
    # on them still used real, point-in-time data.
    scored = [c for c in cases if c.get("status") != "no prices"
              and not str(c.get("status", "")).startswith("not testable")]
    warned = [c for c in scored if c.get("first_warning")]
    flagged = [c for c in scored if c.get("first_flag")]

    def leads(rows: list[dict], key: str, field: str) -> list[int]:
        return [r[key][field] for r in rows if r[key].get(field) is not None]

    s = {
        "cases": len(cases), "with_prices": len(scored),
        "warned": len(warned), "flagged": len(flagged),
        "warn_recall": round(len(warned) / len(scored), 3) if scored else None,
        "flag_recall": round(len(flagged) / len(scored), 3) if scored else None,
        "median_warn_lead_to_collapse": _med(leads(warned, "first_warning", "trading_days_before_collapse")),
        "median_warn_lead_to_action": _med(leads(warned, "first_warning", "trading_days_before_action")),
        "median_flag_lead_to_collapse": _med(leads(flagged, "first_flag", "trading_days_before_collapse")),
        "warned_before_peak": sum(1 for c in warned if c["first_warning"].get("before_peak")),
        "missed_young": sum(1 for c in scored if str(c.get("status", "")).startswith("spiked only")),
        "not_testable": len(cases) - len(scored),
        "missed_never_screened": sum(1 for c in scored if c.get("status") == "never passed the candidate screen"),
    }
    if control and control["rows"]:
        rows = control["rows"]
        warn = [r for r in rows if r["score"] >= WARN_THRESHOLD]
        flag = [r for r in rows if r["score"] >= FLAG_THRESHOLD]
        quiet = [r for r in rows if r["score"] < WARN_THRESHOLD]
        s["control"] = {
            "sampled": len(rows), "pool": control["pool"],
            "period": [control["first_day"], control["last_day"]],
            "warn_rate": round(len(warn) / len(rows), 3),
            "flag_rate": round(len(flag) / len(rows), 3),
            "halved_after_warn": _share(warn), "halved_after_flag": _share(flag),
            "halved_after_no_warning": _share(quiet),
            "false_warns": sum(1 for r in warn if not r["halved"]),
            "false_flags": sum(1 for r in flag if not r["halved"]),
        }
    return s


def _share(rows: list[dict]) -> float | None:
    return round(sum(r["halved"] for r in rows) / len(rows), 3) if rows else None


def _med(xs: list[int]) -> float | None:
    return median(xs) if xs else None


# ---------------------------------------------------------------------------------------
def report_md(summary: dict, cases: list[dict], detector_version: str, run_date: date) -> str:
    s = summary
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"  # noqa: E731
    lines = [
        f"# Historical test: {detector_version} on {s['cases']} prosecuted pump-and-dumps",
        "",
        f"Run on {run_date.isoformat()}. The detector was frozen before this test and was not "
        "changed to fit it. Every day was scored with only what was public that day.",
        "",
        "## Results",
        "",
        f"- Testable cases: {s['with_prices']} of {s['cases']} ({s['not_testable']} start before the "
        "two years of prices the free data plan keeps)",
        f"- Warned (score {WARN_THRESHOLD}+) before the collapse or the regulator's action: "
        f"**{s['warned']} of {s['with_prices']} ({pct(s['warn_recall'])})**",
        f"- Flagged (score {FLAG_THRESHOLD}+) before then: {s['flagged']} of {s['with_prices']} ({pct(s['flag_recall'])})",
        f"- Median notice from first warning to the collapse: {s['median_warn_lead_to_collapse']} trading days",
        f"- Median notice from first warning to the regulator's action: {s['median_warn_lead_to_action']} trading days",
        f"- Warned before the stock's peak: {s['warned_before_peak']} of {s['warned']}",
        f"- Missed because the stock spiked only in its first 30 trading days: {s['missed_young']}",
        f"- Missed because the stock never passed the candidate screen: {s['missed_never_screened']}",
        "",
    ]
    c = s.get("control")
    if c:
        lines += [
            "## False alarms: a random sample of ordinary spikes",
            "",
            f"{c['sampled']} spikes drawn at random from {c['pool']} that passed the same screen between "
            f"{c['period'][0]} and {c['period'][1]}, scored the same way.",
            "",
            f"- Warned on {pct(c['warn_rate'])} of them, flagged {pct(c['flag_rate'])}",
            f"- Halved within 30 trading days: {pct(c['halved_after_warn'])} after a warning, "
            f"{pct(c['halved_after_flag'])} after a flag, {pct(c['halved_after_no_warning'])} with no warning",
            f"- Warnings on stocks that did not halve: {c['false_warns']}; flags: {c['false_flags']}",
            "",
        ]
    lines += ["## Each case", "",
              "| Stock | Action | First warning | Notice before collapse | Collapse | Status |",
              "|---|---|---|---|---|---|"]
    for k in cases:
        w = k.get("first_warning") or {}
        col = k.get("collapse") or {}
        notice = w.get("trading_days_before_collapse")
        if notice is None and w:
            notice = f"{w.get('trading_days_before_action')} before action"
        lines.append(
            f"| {k['ticker']} ({k['company']}) | [{k['action']}]({k['source']}), {k['ref']} | "
            f"{(w.get('date') or 'none')}{' (score ' + str(w['score']) + ')' if w else ''} | "
            f"{notice if w else ''} | {col.get('day') or ''} {col.get('how', '')} | {k.get('status', '')} |")
    missed = [k for k in cases if not k.get("days") and k.get("biggest_up_days")]
    if missed:
        lines += ["", "## Why the misses were never scored", "",
                  "Each stock's biggest one-day gain before the collapse or the regulator's action, "
                  "and the screen rules it failed.", "",
                  "| Stock | Day | Rise | Volume vs normal | Days of history | Failed |",
                  "|---|---|---|---|---|---|"]
        for k in missed:
            b = k["biggest_up_days"][0]
            rel = f"{b['rel_volume']}x" if b["rel_volume"] is not None else "n/a"
            lines.append(f"| {k['ticker']} | {b['date']} | {b['pct_change']:+.0%} | {rel} | "
                         f"{b['history_days']} | {', '.join(b['failed']) or 'none'} |")
    lines += ["", "## Method", "",
              "Prices: Massive daily bars, split-adjusted, including delisted stocks. "
              f"Each case replays the {LOOKBACK_DAYS} calendar days before the regulator's action. "
              "On each day the stock passes the published screen "
              f"(up {SCREEN['min_day_change']:.0%}+, {SCREEN['min_rel_volume']}x normal volume, "
              f"{SCREEN['min_history_days']}+ days of history), it is scored with news and SEC filings "
              "dated that day or earlier and the company's size that week. Yahoo headlines are left "
              "out because that feed only has current stories, so the news check is a little weaker "
              "than in the nightly scan.",
              "",
              "A collapse is the first close at half the run-up's peak or lower, or a one-day fall of "
              "40% or more. A warning only counts if it came before the collapse and on or before the "
              "regulator's action.",
              ""]
    return "\n".join(lines)


def run_study(md, detector: Detector, out_dir: Path, control_conn: Connection | None = None,  # noqa: ANN001
              control_n: int = 120, cases: list[dict] | None = None, log=print) -> dict:  # noqa: ANN001
    from .study_cases import CASES
    cases = cases if cases is not None else CASES
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for case in cases:
            log(f"case {case['ticker']} ({case['ref']})")
            try:
                r = run_case(case, md, detector, Path(tmp))
            except Exception as exc:  # noqa: BLE001  one bad case must not stop the study
                r = {**case, "status": f"error: {exc}"[:200], "days": []}
            log(f"  {r.get('status')}: warning {r.get('first_warning')}")
            results.append(r)
    control = None
    if control_conn is not None and control_n > 0:
        log(f"control sample of {control_n}")
        control = control_sample(control_conn, md, detector, control_n,
                                 exclude={c["ticker"] for c in cases})
    summary = summarize(results, control)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"detector_version": detector.version, "screen": SCREEN, "run_date": date.today().isoformat(),
               "summary": summary, "cases": results, "control": control}
    (out_dir / "results.json").write_text(json.dumps(without_prices(payload), indent=1, default=str))
    (out_dir / "README.md").write_text(report_md(summary, results, detector.version, date.today()))
    return payload
