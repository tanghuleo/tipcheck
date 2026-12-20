"""Build a demo database from the fictional sample market.

Everything here is invented: tickers contain a digit, creators are named "Sample ...", and
the site shows a banner saying so. Use it to see the site working before real data exists.
"""
from __future__ import annotations

import random
import shutil
from datetime import timedelta

from sqlalchemy import select

from . import db, outcomes, store
from .config import ROOT, settings
from .data.sample import BENCHMARK, SampleMarket
from .detector.base import load_detector
from .scan import run_scan

DEMO_LEDGER = ROOT / "demo-ledger"

CREATORS = [
    ("sample-market-mike", "Sample Market Mike", "YouTube", 410_000),
    ("sample-penny-picks", "Sample Penny Picks", "TikTok", 1_200_000),
    ("sample-value-notes", "Sample Value Notes", "Newsletter", 38_000),
    ("sample-moonshot-daily", "Sample Moonshot Daily", "X", 260_000),
    ("sample-dividend-dana", "Sample Dividend Desk", "Podcast", 95_000),
    ("sample-chart-school", "Sample Chart School", "YouTube", 150_000),
]


def build_demo(days: int = 260, n_stocks: int = 420, seed: int = 7, engine=None) -> None:
    m = SampleMarket(days=days, n_stocks=n_stocks, seed=seed)
    SampleMarket._shared = m
    eng = engine or db.get_engine()
    db.metadata.drop_all(eng)
    db.metadata.create_all(eng)
    if DEMO_LEDGER.exists():
        shutil.rmtree(DEMO_LEDGER)
    det = load_detector()
    rng = random.Random(seed)

    with eng.begin() as conn:
        for i, d in enumerate(m.days):
            store.upsert_bars(conn, m.grouped_daily(d))
            if i >= 60:
                run_scan(conn, m, det, d, mode="sample", fetch=False, write_ledger=True,
                         ledger_dir=DEMO_LEDGER)
        outcomes.update_outcomes(conn)
        for s in m.stocks:
            info = m.ticker_info(s.ticker)
            if info:
                store.save_info(conn, info)
        _seed_people(conn, m, rng)
    print(f"Demo built: {len(m.days)} days, {len(m.stocks)} fictional stocks, ledger in {DEMO_LEDGER}")


def _seed_people(conn, m: SampleMarket, rng: random.Random) -> None:  # noqa: ANN001
    flagged = conn.execute(select(db.scores).where(db.scores.c.flagged.is_(True))
                           .order_by(db.scores.c.scan_date)).all()
    last = m.days[-1]

    # Tips: pump targets attract many identical tips; a few random stocks get one or two.
    for s in flagged:
        kind = m.kind_of(s.ticker)
        n = rng.randint(4, 26) if kind == "pump" else rng.randint(0, 3)
        for k in range(n):
            d = s.scan_date - timedelta(days=rng.randint(0, 3))
            conn.execute(db.tips.insert().prefix_with("OR IGNORE"), {
                "ticker": s.ticker, "date": d, "channel": rng.choice(
                    ["group_chat", "group_chat", "dm", "social_post", "ad", "friend"]),
                "device_hash": f"demo-{s.ticker}-{k}",
            })
        if kind == "pump" and rng.random() < 0.35:
            conn.execute(db.credits.insert().prefix_with("OR IGNORE"), {
                "ticker": s.ticker, "date": s.scan_date + timedelta(days=rng.randint(0, 2)),
                "handle": rng.choice(["quietbear", "nota_bot", "lincolnhs_econ", "ledgerlily", "j_marsh"]),
                "device_hash": f"credit-{s.ticker}",
            })
        if rng.random() < 0.6:
            planning = rng.random() < 0.7
            conn.execute(db.decisions.insert().prefix_with("OR IGNORE"), {
                "ticker": s.ticker, "date": s.scan_date, "was_planning": planning,
                "still_planning": (rng.random() < 0.25) if planning else None,
                "amount": rng.choice([50, 100, 200, 300, 500, 1000]) if planning else None,
                "device_hash": f"dec-{s.ticker}",
            })

    # Regulatory events: suspend a few of the pump schemes some weeks after they peaked.
    pumps = sorted({s.ticker: s for s in flagged if m.kind_of(s.ticker) == "pump"}.values(),
                   key=lambda s: s.scan_date)
    for s in pumps[::4]:
        d = s.scan_date + timedelta(days=rng.randint(12, 45))
        if d <= last:
            conn.execute(db.events.insert(), {
                "ticker": s.ticker, "company": (store.cached_info(conn, s.ticker) or None) and
                store.cached_info(conn, s.ticker).name, "date": d, "kind": "suspension",
                "title": f"Sample order of suspension of trading in {s.ticker}",
                "url": f"https://example.invalid/sample-suspension/{s.ticker}",
            })
    if pumps:
        s = pumps[0]
        conn.execute(db.events.insert(), {
            "ticker": s.ticker, "company": None, "date": last - timedelta(days=10), "kind": "fair_fund",
            "title": f"Sample Fair Fund claims process opened for investors in {s.ticker}",
            "url": "https://example.invalid/sample-fair-fund",
        })

    # Creators and their calls. Some creators keep promoting stocks right before they're flagged.
    all_flagged = [s for s in flagged]
    ordinary = [s.ticker for s in m.stocks[1:] if s.kind == "normal"]
    for slug, name, platform, followers in CREATORS:
        cid = conn.execute(db.creators.insert(), {
            "slug": slug, "name": name, "platform": platform, "followers": followers,
            "url": "https://example.invalid/" + slug,
        }).inserted_primary_key[0]
        pumpy = slug in {"sample-penny-picks", "sample-moonshot-daily"}
        for k in range(rng.randint(14, 24)):
            if pumpy and rng.random() < 0.55 and all_flagged:
                s = rng.choice(all_flagged)
                ticker, day = s.ticker, s.scan_date - timedelta(days=rng.randint(0, 3))
            else:
                ticker = rng.choice(ordinary)
                day = m.days[rng.randint(70, len(m.days) - 40)]
            status = "approved" if rng.random() < 0.85 else "pending"
            conn.execute(db.calls.insert(), {
                "creator_id": cid, "ticker": ticker, "direction": "up" if rng.random() < 0.9 else "down",
                "call_date": day, "horizon_days": 30,
                "quote": rng.choice([
                    f"{ticker} is about to explode, get in before Friday",
                    f"I'm buying more {ticker} this week",
                    f"{ticker} could double from here",
                    f"Watching {ticker} closely, looks undervalued",
                    f"{ticker} is my top pick this month",
                ]),
                "source_url": f"https://example.invalid/{slug}/{k}",
                "status": status, "extracted_by": "sample",
            })
    # Benchmark sanity: make sure the index exists for creator scoring.
    assert store.known_ticker(conn, BENCHMARK)
    _ = settings
