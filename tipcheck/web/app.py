"""The public website."""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import (
    HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select

from .. import db, public, stats, store
from ..config import settings
from .. import backtest, promoter_cases
from ..creators.score import MIN_PUBLIC_CALLS, all_cards, is_public, report_card
from ..data.base import get_market_data
from ..detector.base import (
    FLAG_THRESHOLD, LEVEL_TEXT, WARN_THRESHOLD, Signal, Verdict, level_for, load_detector,
)
from ..outcomes import outcomes_for
from ..scan import SCREEN, check_ticker
from . import cards, charts, tradingview
from .icons import icon

HERE = Path(__file__).parent
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,7}$")
CHANNELS = {
    "group_chat": "A group chat (WhatsApp, Telegram, Discord, iMessage)",
    "dm": "A direct message from someone I don't know well",
    "social_post": "A social media post or video",
    "ad": "An ad",
    "friend": "A friend or family member",
    "other": "Somewhere else",
}

app = FastAPI(title=settings.site_name, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


# ---- formatting helpers ---------------------------------------------------------------------
def pct(v, signed: bool = True, digits: int = 0) -> str:  # noqa: ANN001
    if v is None:
        return "–"
    s = f"{v * 100:+.{digits}f}%" if signed else f"{v * 100:.{digits}f}%"
    return s.replace("-", "\u2212")


def money(v) -> str:  # noqa: ANN001
    if v is None:
        return "–"
    if v >= 1e9:
        return f"${v / 1e9:,.1f} billion"
    if v >= 1e6:
        return f"${v / 1e6:,.0f} million"
    if v == 0:
        return "$0"
    return f"${v:,.2f}" if v >= 1 else f"${v:.3f}"


def tidy(text) -> str:  # noqa: ANN001
    """Signal details saved by the detector, without the dollar amounts it worked from: the
    data plan doesn't allow showing its prices publicly. Limits written in our own rules stay."""
    out = re.sub(r"the high of \$[\d,]+(?:\.\d+)?", "the day's high", str(text or ""))
    out = re.sub(r"market value about \$([\d,]+) million", lambda m: "market value "
                 + ("under" if int(m[1].replace(",", "")) < 50 else "over") + " $50 million", out)
    return re.sub(r"company worth about \$[\d,]+ million, over the", "company worth more than the", out)


def price(v) -> str:  # noqa: ANN001
    if v is None:
        return "–"
    return f"${v:,.2f}" if v >= 1 else f"${v:.4f}"


def nice_date(d) -> str:  # noqa: ANN001
    if not d:
        return "–"
    return f"{d:%b} {d.day}, {d.year}"


def tone(v) -> str:  # noqa: ANN001
    if v is None:
        return ""
    return "down" if v < 0 else "up" if v > 0 else ""


def sb_url(h: int) -> str:
    if settings.static_site:
        return "/scoreboard" if h == 30 else f"/scoreboard/{h}"
    return f"/scoreboard?h={h}"


def flagged_url(page: int) -> str:
    if settings.static_site:
        return "/flagged" if page == 1 else f"/flagged/{page}"
    return f"/flagged?page={page}"


templates.env.filters.update(pct=pct, money=money, price=price, nice_date=nice_date, tone=tone, tidy=tidy)
templates.env.globals.update(
    settings=settings, LEVEL_TEXT=LEVEL_TEXT, level_for=level_for, CHANNELS=CHANNELS,
    FLAG_THRESHOLD=FLAG_THRESHOLD, WARN_THRESHOLD=WARN_THRESHOLD, icon=icon,
    static_site=settings.static_site, sb_url=sb_url, flagged_url=flagged_url,
    LEVEL_ICON={"pump": "triangle-alert", "warn": "circle-alert", "clear": "circle-check", "none": "info"},
    LEVEL_SHORT={"pump": "Pump pattern", "warn": "Warning signs", "clear": "No pump pattern", "none": "No data"},
)


def use_static(on: bool = True) -> None:
    """Switch page rendering to static mode (for `python -m tipcheck build`)."""
    object.__setattr__(settings, "static_site", on)
    templates.env.globals["static_site"] = on


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    ctx.setdefault("demo", settings.data_source == "sample" and settings.demo_banner)
    ctx.setdefault("canonical", settings.site_url + request.url.path)
    ctx.setdefault("tape", tape())
    resp = templates.TemplateResponse(request, name, ctx, status_code=status_code)
    _ensure_device(request, resp)
    return resp


# ---- shared state -------------------------------------------------------------------------
_detector = None
_md = None
_exchanges: dict[str, str] = {}  # ticker -> exchange code, filled by the static build
_cache: dict[str, tuple[float, object]] = {}


def detector():
    global _detector
    if _detector is None:
        _detector = load_detector()
    return _detector


def market():
    global _md
    if _md is None:
        _md = get_market_data()
    return _md


def cached(key: str, ttl: float, fn):  # noqa: ANN001
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.monotonic(), val)
    return val


def scoreboard(conn, horizon: int = 30):  # noqa: ANN001
    # Only the current detector counts: earlier versions re-scored the same days while it was built.
    return cached(f"sb{horizon}", 600, lambda: stats.scoreboard(conn, horizon, version=detector().version))


def record_line(conn) -> str:  # noqa: ANN001
    sb = scoreboard(conn)
    if not sb.flagged.n:
        return "No flags have reached their 30-day result yet."
    return (f"Stocks flagged like this fell a median {pct(-sb.flagged.median_ret, False)} within 30 trading days "
            f"({sb.flagged.n} flags), against {pct(sb.control.median_ret)} for similar spikes it scored low.")


def _device_id(request: Request) -> str:
    return request.cookies.get("tc_id") or request.state.__dict__.get("new_tc_id") or ""


def _ensure_device(request: Request, resp: Response) -> None:
    if not request.cookies.get("tc_id"):
        new = request.state.__dict__.get("new_tc_id") or secrets.token_urlsafe(16)
        resp.set_cookie("tc_id", new, max_age=3600 * 24 * 365, httponly=True, samesite="lax")


def device_hash(request: Request) -> str:
    raw = request.cookies.get("tc_id")
    if not raw:
        raw = request.state.__dict__.setdefault("new_tc_id", secrets.token_urlsafe(16))
    ip = request.client.host if request.client else ""
    return hashlib.sha256(f"{settings.secret_salt}|{raw}|{ip}".encode()).hexdigest()


def norm_ticker(raw: str) -> str | None:
    t = (raw or "").strip().upper().lstrip("$").replace(" ", "")
    return t if TICKER_RE.match(t) else None


# ---- verdict assembly -----------------------------------------------------------------------
def stored_verdict(conn, ticker: str, day) -> Verdict | None:  # noqa: ANN001
    """The nightly scan's own verdict for this stock and day, if it was scored, so the page
    matches the public ledger exactly."""
    if not day:
        return None
    r = conn.execute(select(db.scores).where(
        db.scores.c.ticker == ticker, db.scores.c.scan_date == day,
        db.scores.c.detector_version == detector().version)).first()
    if r is None:
        return None
    news = r.news or {}
    return Verdict(
        ticker=ticker, day=day, score=r.score, signals=[Signal(**s) for s in (r.signals or [])],
        news_explains=bool(news.get("explains")), explaining_news=list(news.get("items") or []),
        version=r.detector_version, pct_change=r.pct_change, rel_volume=r.rel_volume,
        news_seen=list(news.get("seen") or []), news_checked=news.get("checked", True),
    )


def stock_view(conn, ticker: str) -> dict | None:  # noqa: ANN001
    last_day = store.last_trading_day(conn)
    hist = store.history(conn, ticker, last_day, 130) if last_day else []
    if not hist:
        return None
    verdict = stored_verdict(conn, ticker, hist[-1].date) or check_ticker(conn, market(), detector(), ticker)
    verdict = public.verdict(verdict)  # no Yahoo headline text on the site
    flags = conn.execute(select(db.scores).where(db.scores.c.ticker == ticker, db.scores.c.flagged.is_(True))
                         .order_by(db.scores.c.scan_date.desc())).all()
    flag_rows = []
    for f in flags:
        oc = outcomes_for(conn, f.id)
        flag_rows.append({"row": f, "outcomes": oc, "ledger_url": ledger_url(f.scan_date, f.detector_version)})
    week_ago = (last_day or date.today()) - timedelta(days=7)
    tip_rows = conn.execute(select(db.tips.c.channel, func.count()).where(
        db.tips.c.ticker == ticker, db.tips.c.date > week_ago).group_by(db.tips.c.channel)).all()
    tip_total = sum(n for _, n in tip_rows)
    events = conn.execute(select(db.events).where(db.events.c.ticker == ticker)
                          .order_by(db.events.c.date.desc())).all()
    collapsed = any(fr["outcomes"].get(30, {}).get("fell_50") or fr["outcomes"].get(10, {}).get("fell_50")
                    for fr in flag_rows) or any(e.kind in ("suspension", "charge") for e in events)
    credits = []
    if collapsed:
        first_event = min((e.date for e in events if e.kind in ("suspension", "charge")), default=None)
        credits = [
            {"handle": c.handle, "date": c.date,
             "days_before": (first_event - c.date).days if first_event else None}
            for c in conn.execute(select(db.credits).where(db.credits.c.ticker == ticker)
                                  .order_by(db.credits.c.date).limit(10))
        ]
    calls = conn.execute(
        select(db.calls, db.creators.c.name, db.creators.c.slug)
        .join(db.creators, db.creators.c.id == db.calls.c.creator_id)
        .where(db.calls.c.ticker == ticker, db.calls.c.status == "approved")
        .order_by(db.calls.c.call_date.desc()).limit(12)).all()
    info = store.cached_info(conn, ticker)
    exchange = _exchanges.get(ticker) or (info.exchange if info else None)
    recent_flag = None
    if flags and last_day:
        days = store.trading_days(conn, flags[0].scan_date, last_day)
        if len(days) <= 31:
            f0 = flags[0]
            recent_flag = {"date": f0.scan_date,
                           "change": hist[-1].close / f0.close - 1 if f0.close else None}
    return {
        "ticker": ticker, "info": info, "verdict": verdict, "last_day": last_day,
        "level": verdict.level if verdict else "none", "flags": flag_rows, "tips": tip_total,
        "tip_channels": [(CHANNELS.get(c, c), n) for c, n in sorted(tip_rows, key=lambda r: -r[1])],
        "events": events, "credits": credits, "calls": calls,
        "tv_symbol": tradingview.symbol(ticker, exchange, hist[-1].otc),
        "recent_flag": recent_flag,
        "record": record_line(conn),
    }


def has_card(view: dict) -> bool:
    """The static site draws a preview card only for stocks worth sharing a warning about."""
    return not settings.static_site or view["level"] in ("pump", "warn") or bool(view["flags"])


def ledger_url(day: date, version: str) -> str | None:
    if not settings.ledger_public_url:
        return None
    return f"{settings.ledger_public_url.rstrip('/')}/{version}/{day.year}/{day.isoformat()}.json"


def verdict_reasons(view: dict) -> list[str]:
    v = view["verdict"]
    if not v:
        return []
    out = [f"{s.label}: {tidy(s.detail)}" for s in v.signals if s.fired]
    rf = view.get("recent_flag")
    if rf and v.level != "pump":
        out.insert(0, f"Flagged {nice_date(rf['date'])}; {pct(rf['change'])} since, as of the last close")
    for e in view.get("events", []):
        if e.kind in ("suspension", "charge"):
            out.insert(0, f"SEC {'suspended trading' if e.kind == 'suspension' else 'charges'} on {nice_date(e.date)}")
            break
    if v.news_explains:
        out.insert(0, "Recent news may explain the move: " + v.explaining_news[0])
    if view["tips"]:
        out.append(f"{view['tips']} people reported getting a tip about it this week")
    return out


# ---- pages ------------------------------------------------------------------------------------
def recent_flags(conn, last_day, n_scans: int = 5) -> list[dict]:  # noqa: ANN001
    """Stocks flagged in the last few scans, newest flag per stock, with the move since."""
    version = detector().version
    recent_days = [r[0] for r in conn.execute(
        select(db.scans.c.date).where(db.scans.c.detector_version == version)
        .order_by(db.scans.c.date.desc()).limit(n_scans))]
    if not recent_days:
        return []
    rows = conn.execute(
        select(db.scores).where(db.scores.c.flagged.is_(True), db.scores.c.scan_date.in_(recent_days),
                                db.scores.c.detector_version == version)
        .order_by(db.scores.c.scan_date.desc(), db.scores.c.score.desc())).all()
    out, seen = [], set()
    for r in rows:
        if r.ticker in seen:
            continue
        seen.add(r.ticker)
        bars = store.history(conn, r.ticker, last_day, 45)
        since = (bars[-1].close / r.close - 1) if bars and r.close else None
        item = {"row": r, "since": since, "n_flags": sum(1 for x in rows if x.ticker == r.ticker)}
        out.append(item)
    return out


def tape() -> list[dict]:
    def build():
        with db.get_engine().connect() as conn:
            last_day = store.last_trading_day(conn)
            return [{"ticker": f["row"].ticker, "move": f["row"].pct_change, "score": f["row"].score,
                     "since": f["since"]} for f in recent_flags(conn, last_day)[:12]] if last_day else []
    return cached("tape", 600, build)


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    with db.get_engine().connect() as conn:
        last_day = store.last_trading_day(conn)
        flagged = recent_flags(conn, last_day) if last_day else []
        tipped = conn.execute(
            select(db.tips.c.ticker, func.count().label("n")).where(
                db.tips.c.date > (last_day or date.today()) - timedelta(days=7))
            .group_by(db.tips.c.ticker).order_by(func.count().desc()).limit(8)).all()
        sb = scoreboard(conn)
        example = None
        pick = (tipped[0].ticker if tipped else None) or (flagged[0]["row"].ticker if flagged else None)
        if pick:
            view = stock_view(conn, pick)
            if view and view["verdict"]:
                example = {"v": view, "reasons": verdict_reasons(view)[:3]}
        return render(request, "home.html", last_day=last_day, flagged=flagged, tipped=tipped, sb=sb,
                      record=record_line(conn), example=example, bands=charts.band_bars(sb.bands, width=480))


@app.get("/check")
def check(t: str = ""):
    ticker = norm_ticker(t)
    if not ticker:
        return RedirectResponse("/?bad=1", status_code=303)
    return RedirectResponse(f"/stock/{ticker}", status_code=303)


@app.get("/stock/{ticker}", response_class=HTMLResponse)
def stock(request: Request, ticker: str):
    t = norm_ticker(ticker)
    if not t:
        raise HTTPException(404)
    if t != ticker:
        return RedirectResponse(f"/stock/{t}", status_code=301)
    with db.get_engine().connect() as conn:
        view = stock_view(conn, t)
        if view is None:
            return render(request, "unknown.html", status_code=404, ticker=t)
        return render(request, "stock.html", v=view, reasons=verdict_reasons(view),
                      og_image=f"{settings.site_url}/card/{t}.png" if has_card(view)
                      else f"{settings.site_url}/icons/512.png")


@app.get("/card/{ticker}.png")
def card(ticker: str):
    t = norm_ticker(ticker)
    if not t:
        raise HTTPException(404)
    with db.get_engine().connect() as conn:
        view = stock_view(conn, t)
        if view is None:
            raise HTTPException(404)
        v = view["verdict"]
        png = cards.verdict_card(
            settings.site_name, t, view["level"], LEVEL_TEXT[view["level"]],
            v.score if v else None, view["last_day"], verdict_reasons(view), _short_record(conn))
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


def _short_record(conn) -> str:  # noqa: ANN001
    sb = scoreboard(conn)
    if not sb.flagged.n:
        return "Track record: building, see the scoreboard"
    return f"Past flags fell a median {pct(-sb.flagged.median_ret, False)} in 30 trading days ({sb.flagged.n} flags)"


@app.get("/flagged", response_class=HTMLResponse)
def flagged_list(request: Request, page: int = 1):
    per = 50
    with db.get_engine().connect() as conn:
        current = (db.scores.c.flagged.is_(True)) & (db.scores.c.detector_version == detector().version)
        rows = conn.execute(select(db.scores).where(current)
                            .order_by(db.scores.c.scan_date.desc(), db.scores.c.score.desc())
                            .limit(per).offset((page - 1) * per)).all()
        results = {}
        for r in rows:
            results[r.id] = outcomes_for(conn, r.id)
        total = conn.execute(select(func.count()).select_from(db.scores).where(current)).scalar()
    return render(request, "flagged.html", rows=rows, results=results, page=page,
                  pages=max(1, -(-total // per)), total=total)


@app.get("/scoreboard", response_class=HTMLResponse)
def scoreboard_page(request: Request, h: int = 30):
    if h not in (5, 10, 30):
        h = 30
    with db.get_engine().connect() as conn:
        sb = scoreboard(conn, h)
        scans = conn.execute(select(db.scans).where(db.scans.c.detector_version == detector().version)
                             .order_by(db.scans.c.date.desc()).limit(10)).all()
        live_start = conn.execute(select(func.min(db.scans.c.date)).where(
            db.scans.c.mode == "live", db.scans.c.detector_version == detector().version)).scalar()
        planning = conn.execute(select(func.count()).select_from(db.decisions).where(db.decisions.c.was_planning.is_(True))).scalar()
        changed = conn.execute(select(func.count()).select_from(db.decisions).where(
            db.decisions.c.was_planning.is_(True), db.decisions.c.still_planning.is_(False))).scalar()
        avoided = _avoided(conn)
    return render(request, "scoreboard.html", sb=sb, h=h, chart=charts.band_bars(sb.bands), scans=scans,
                  planning=planning, changed=changed, avoided=avoided, ledger_url=ledger_url,
                  bt=backtest.load(), live_start=live_start,
                  first_results=add_trading_days(live_start, h) if live_start else None)


def add_trading_days(day: date, n: int) -> date:
    """Roughly when a flag made on `day` gets its n-trading-day result (weekdays only)."""
    while n:
        day += timedelta(days=1)
        if day.weekday() < 5:
            n -= 1
    return day


def _avoided(conn) -> float:  # noqa: ANN001
    """Self-reported amounts people decided not to invest, times the stock's later fall."""
    total = 0.0
    rows = conn.execute(select(db.decisions).where(
        db.decisions.c.was_planning.is_(True), db.decisions.c.still_planning.is_(False),
        db.decisions.c.amount.is_not(None))).all()
    for r in rows:
        start = store.history(conn, r.ticker, r.date, 1)
        after = store.bars_after(conn, r.ticker, r.date, 30)
        if start and after:
            change = after[-1].close / start[-1].close - 1
            if change < 0:
                total += r.amount * -change
    return total


@app.get("/method", response_class=HTMLResponse)
def method(request: Request):
    return render(request, "method.html", screen=SCREEN, version=detector().version,
                  ledger_public=settings.ledger_public_url)


@app.get("/tip", response_class=HTMLResponse)
def tip_page(request: Request, t: str = "", text: str = "", title: str = "", url: str = ""):
    # `text`, `title` and `url` arrive from the phone's share sheet (web app share target).
    shared = " ".join(x for x in (title, text, url) if x)
    return render(request, "tip.html", ticker=norm_ticker(t) or "", shared=shared)


@app.get("/promoters", response_class=HTMLResponse)
def promoters(request: Request):
    with db.get_engine().connect() as conn:
        cards_ = cached("cards", 600, lambda: all_cards(conn))
        watched = conn.execute(select(func.count()).select_from(db.creators)
                               .where(db.creators.c.platform != "community")).scalar() or 0
        n_calls = conn.execute(select(func.count()).select_from(db.calls)).scalar() or 0
        n_checked = conn.execute(select(func.count()).select_from(db.calls)
                                 .where(db.calls.c.status != "pending")).scalar() or 0
    cards_ = sorted(cards_, key=lambda c: -(c.creator.get("followers") or 0))
    return render(request, "promoters.html", cards=cards_, sec_cases=promoter_cases.CASES,
                  status_tone=promoter_cases.STATUS_TONE, watched=watched, n_calls=n_calls,
                  n_checked=n_checked, min_calls=MIN_PUBLIC_CALLS)


@app.get("/promoter/{slug}", response_class=HTMLResponse)
def promoter(request: Request, slug: str):
    with db.get_engine().connect() as conn:
        cid = conn.execute(select(db.creators.c.id).where(db.creators.c.slug == slug)).scalar()
        if not cid:
            raise HTTPException(404)
        card_ = report_card(conn, cid)
    if not card_ or not is_public(card_):
        raise HTTPException(404)
    return render(request, "promoter.html", c=card_)


@app.get("/about", response_class=HTMLResponse)
def about(request: Request, sent: int = 0):
    return render(request, "about.html", sent=sent)


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return render(request, "privacy.html")


@app.post("/correction")
def correction(request: Request, page: str = Form(...), message: str = Form(...), contact: str = Form("")):
    if len(message.strip()) < 5:
        return RedirectResponse("/about?sent=0#correct", status_code=303)
    with db.get_engine().begin() as conn:
        conn.execute(db.corrections.insert().values(page=page[:300], message=message[:4000], contact=contact[:200]))
    return RedirectResponse("/about?sent=1#correct", status_code=303)


@app.get("/offline", response_class=HTMLResponse)
def offline(request: Request):
    return render(request, "offline.html")


# ---- JSON API (used by the tip flow, the watchlist and a future Discord bot) ---------------------
@app.get("/api/check/{ticker}")
def api_check(ticker: str):
    t = norm_ticker(ticker)
    if not t:
        raise HTTPException(400, "Not a ticker")
    with db.get_engine().connect() as conn:
        view = stock_view(conn, t)
        if view is None:
            return JSONResponse({"ticker": t, "known": False}, status_code=404)
        v = view["verdict"]
        return {
            "ticker": t, "known": True, "level": view["level"], "headline": LEVEL_TEXT[view["level"]],
            "score": v.score if v else None, "as_of": view["last_day"].isoformat() if view["last_day"] else None,
            "as_of_text": nice_date(view["last_day"]) if view["last_day"] else None,
            "reasons": verdict_reasons(view),
            "news_explains": bool(v and v.news_explains), "tips_this_week": view["tips"],
            "flagged_dates": [fr["row"].scan_date.isoformat() for fr in view["flags"]],
            "company": view["info"].name if view["info"] else None,
            "record": view["record"], "url": f"{settings.site_url}/stock/{t}",
            "detector_version": detector().version,
        }


class TipIn(BaseModel):
    ticker: str
    channel: str = Field(default="other")


_ip_counts: dict[str, list[float]] = {}


def _rate_ok(request: Request, limit: int = 40, window: float = 86400) -> bool:
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    hits = [t for t in _ip_counts.get(ip, []) if now - t < window]
    if len(hits) >= limit:
        _ip_counts[ip] = hits
        return False
    hits.append(now)
    _ip_counts[ip] = hits
    return True


@app.post("/api/tip")
def api_tip(request: Request, body: TipIn):
    t = norm_ticker(body.ticker)
    if not t:
        raise HTTPException(400, "Not a ticker")
    channel = body.channel if body.channel in CHANNELS else "other"
    resp = JSONResponse({})
    counted = False
    if _rate_ok(request):
        with db.get_engine().begin() as conn:
            if store.known_ticker(conn, t):
                dh = device_hash(request)
                exists = conn.execute(select(db.tips.c.id).where(
                    db.tips.c.ticker == t, db.tips.c.date == date.today(), db.tips.c.device_hash == dh)).first()
                if not exists:
                    conn.execute(db.tips.insert().values(ticker=t, date=date.today(), channel=channel, device_hash=dh))
                    counted = True
    with db.get_engine().connect() as conn:
        last_day = store.last_trading_day(conn) or date.today()
        n = conn.execute(select(func.count()).select_from(db.tips).where(
            db.tips.c.ticker == t, db.tips.c.date > min(last_day, date.today()) - timedelta(days=7))).scalar()
    resp = JSONResponse({"ticker": t, "counted": counted, "tips_this_week": n})
    _ensure_device(request, resp)
    return resp


class DecisionIn(BaseModel):
    ticker: str
    was_planning: bool
    still_planning: bool | None = None
    amount: float | None = Field(default=None, ge=0, le=10_000_000)


@app.post("/api/decision")
def api_decision(request: Request, body: DecisionIn):
    t = norm_ticker(body.ticker)
    if not t:
        raise HTTPException(400)
    dh = device_hash(request)
    with db.get_engine().begin() as conn:
        conn.execute(db.decisions.delete().where(and_(
            db.decisions.c.ticker == t, db.decisions.c.date == date.today(), db.decisions.c.device_hash == dh)))
        conn.execute(db.decisions.insert().values(
            ticker=t, date=date.today(), was_planning=body.was_planning,
            still_planning=body.still_planning if body.was_planning else None,
            amount=body.amount if body.was_planning else None, device_hash=dh))
    resp = JSONResponse({"ok": True})
    _ensure_device(request, resp)
    return resp


class CreditIn(BaseModel):
    ticker: str
    handle: str


HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
BLOCKED = re.compile(r"(fuck|shit|nazi|sec_|finra|official|admin)", re.I)


@app.post("/api/credit")
def api_credit(request: Request, body: CreditIn):
    t = norm_ticker(body.ticker)
    handle = body.handle.strip().lstrip("@")
    if not t or not HANDLE_RE.match(handle) or BLOCKED.search(handle):
        raise HTTPException(400, "Handles are 3 to 24 letters, numbers or underscores.")
    dh = device_hash(request)
    with db.get_engine().begin() as conn:
        if conn.execute(select(db.credits.c.id).where(db.credits.c.ticker == t, db.credits.c.device_hash == dh)).first():
            return {"ok": True, "already": True}
        conn.execute(db.credits.insert().values(ticker=t, date=date.today(), handle=handle, device_hash=dh))
    return {"ok": True}


# ---- admin: the review queue -------------------------------------------------------------------
def _admin(token: str) -> None:
    if not settings.admin_token or not secrets.compare_digest(token, settings.admin_token):
        raise HTTPException(403)


@app.get("/admin/review", response_class=HTMLResponse)
def review(request: Request, token: str = ""):
    _admin(token)
    with db.get_engine().connect() as conn:
        rows = conn.execute(
            select(db.calls, db.creators.c.name).join(db.creators, db.creators.c.id == db.calls.c.creator_id)
            .where(db.calls.c.status == "pending").order_by(db.calls.c.call_date.desc()).limit(100)).all()
        fixes = conn.execute(select(db.corrections).where(db.corrections.c.resolved.is_not(True))
                             .order_by(db.corrections.c.created_at.desc()).limit(50)).all()
    return render(request, "admin/review.html", rows=rows, fixes=fixes, token=token)


@app.post("/admin/review/{call_id}")
def review_post(call_id: int, token: str = Form(...), action: str = Form(...), reason: str = Form(""),
                ticker: str = Form(""), direction: str = Form("")):
    _admin(token)
    values = {"status": "approved" if action == "approve" else "rejected",
              "reviewed_at": datetime.now(timezone.utc), "reject_reason": reason[:200] or None}
    if norm_ticker(ticker):
        values["ticker"] = norm_ticker(ticker)
    if direction in ("up", "down"):
        values["direction"] = direction
    with db.get_engine().begin() as conn:
        conn.execute(db.calls.update().where(db.calls.c.id == call_id).values(**values))
    _cache.pop("cards", None)
    return RedirectResponse(f"/admin/review?token={token}", status_code=303)


@app.post("/admin/correction/{cid}")
def correction_done(cid: int, token: str = Form(...)):
    _admin(token)
    with db.get_engine().begin() as conn:
        conn.execute(db.corrections.update().where(db.corrections.c.id == cid).values(resolved=True))
    return RedirectResponse(f"/admin/review?token={token}", status_code=303)


# ---- web app plumbing -------------------------------------------------------------------------
@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({
        "name": settings.site_name,
        "short_name": settings.site_name,
        "description": "Check whether a stock someone is hyping shows the pattern of a pump-and-dump.",
        "start_url": "/?source=app",
        "scope": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#ffffff",
        "icons": [
            {"src": "/icons/192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/icons/512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        # Android: lets people share a suspicious message straight into the tip checker.
        "share_target": {
            "action": "/tip", "method": "GET",
            "params": {"title": "title", "text": "text", "url": "url"},
        },
        "shortcuts": [
            {"name": "Got a tip?", "url": "/tip"},
            {"name": "Scoreboard", "url": "/scoreboard"},
        ],
    }, media_type="application/manifest+json")


BRAND = HERE / "static" / "brand"   # Money Sense Lab icon kit for TipChecker
BRAND_FILES = {"favicon.svg": "image/svg+xml", "favicon.ico": "image/x-icon", "apple-touch-icon.png": "image/png"}


def _brand(name: str, media_type: str) -> Response:
    return Response((BRAND / name).read_bytes(), media_type=media_type,
                    headers={"Cache-Control": "public, max-age=604800"})


@app.get("/icons/{name}.png")
def icon(name: str):
    # The kit's icons are full-bleed squares, so the 512 one doubles as the maskable icon.
    files = {"192": "icon-192.png", "512": "icon-512.png", "maskable-512": "icon-512.png",
             "apple-180": "apple-touch-icon.png"}
    if name not in files:
        raise HTTPException(404)
    return _brand(files[name], "image/png")


@app.get("/og.png")
def og_card():
    """The picture shown when someone shares a page that has no stock card of its own."""
    return Response(cards.site_card(settings.site_name), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/favicon.svg")
def favicon_svg():
    return _brand("favicon.svg", BRAND_FILES["favicon.svg"])


@app.get("/favicon.ico")
def favicon():
    return _brand("favicon.ico", BRAND_FILES["favicon.ico"])


@app.get("/apple-touch-icon.png")
def apple_touch_icon():
    return _brand("apple-touch-icon.png", BRAND_FILES["apple-touch-icon.png"])


@app.get("/sw.js")
def service_worker():
    return Response((HERE / "static" / "sw.js").read_text(), media_type="application/javascript",
                    headers={"Cache-Control": "no-cache"})


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots():
    return f"User-agent: *\nDisallow: /admin/\nDisallow: /api/\nSitemap: {settings.site_url}/sitemap.xml\n"


@app.get("/sitemap.xml")
def sitemap():
    with db.get_engine().connect() as conn:
        tickers = [r[0] for r in conn.execute(select(db.scores.c.ticker).where(db.scores.c.flagged.is_(True)).distinct())]
        slugs = [c.creator["slug"] for c in all_cards(conn)]
    urls = ["/", "/scoreboard", "/method", "/tip", "/promoters", "/flagged", "/about", "/privacy"]
    urls += [f"/stock/{t}" for t in sorted(tickers)] + [f"/promoter/{s}" for s in slugs]
    body = "".join(f"<url><loc>{settings.site_url}{u}</loc></url>" for u in urls)
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>',
                    media_type="application/xml")
