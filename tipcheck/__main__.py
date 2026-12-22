"""Command line: python -m tipcheck <command>

  scan [--date YYYY-MM-DD]      scan the latest closed trading day (the forward test) and write the ledger
  backfill --days N             store N past days of bars without scoring (needed once, for history)
  replay --start D --end D      score past days from stored bars (marked 'replay', never evidence)
  outcomes                      record 5/10/30-day outcomes for every score
  sec-import                    import SEC trading suspensions and Fair Fund notices
  collect                       pull new posts and episodes from tracked creators
  extract                       pull stock calls out of new creator items into the review queue
  track                         seed the creator roster, collect feeds and paid-promotion disclosures,
                                extract calls (after a scan only if TRACKER=on; off by default)
  export-calls                  write every creator call and its post to a JSON file, for review
  verify-ledger                 check every ledger file against its fingerprint
  check-detector                sanity-check the configured detector on the sample market
  demo                          build a demo database from the fictional sample market
  serve [--port 8000]           run the website
  build [--out _site]           write the whole site as plain files for GitHub Pages
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, timedelta

if len(sys.argv) > 1 and sys.argv[1] == "build":
    os.environ["STATIC_SITE"] = "1"  # settings are read once, on first import

from . import db, ledger, outcomes
from .config import settings


def _detector():
    from .detector.base import load_detector
    return load_detector()


def cmd_scan(args) -> None:
    from .data.base import get_market_data
    from .scan import run_scan

    from .tradingday import latest_closed_day

    day = date.fromisoformat(args.date) if args.date else latest_closed_day()
    if (date.today() - day).days > 3:
        sys.exit("A live scan must be run within three days of the trading day. Use `replay` for older days.")
    md = get_market_data()
    det = _detector()
    with db.get_engine().begin() as conn:
        res = run_scan(conn, md, det, day, mode="live")
        n = outcomes.update_outcomes(conn)
    if os.environ.get("TRACKER", "off") == "on":  # creator scorecards were dropped on Dec 22, 2026
        from .creators.run import run_tracker
        with db.get_engine().begin() as conn:
            print("promoter tracker:", run_tracker(conn))
    if res.skipped and not res.verdicts:
        print(f"{day}: no scan (market closed or already scanned)")
        return
    commit = ledger.commit(day)
    if commit:
        with db.get_engine().begin() as conn:
            conn.execute(db.scans.update().where(
                (db.scans.c.date == day) & (db.scans.c.detector_version == det.version)).values(commit=commit))
    print(f"{day}: {res.universe} stocks, {len(res.verdicts)} candidates, {len(res.flagged)} flagged; "
          f"ledger {res.file_hash}; {n} outcomes updated")


def cmd_backfill(args) -> None:
    from .data.base import get_market_data
    from . import store

    md = get_market_data()
    end = date.today() - timedelta(days=1)
    d = end - timedelta(days=int(args.days * 7 / 5) + 5)
    with db.get_engine().begin() as conn:
        have = set(store.trading_days(conn))
    while d <= end:
        if d.weekday() < 5 and d not in have:
            try:
                bars = md.grouped_daily(d)
            except Exception as e:  # e.g. today's prices aren't published yet (403 before 8:15 PM ET)
                print(f"{d}: not available yet ({e.__class__.__name__}); stopping here")
                break
            if bars:
                with db.get_engine().begin() as conn:
                    store.upsert_bars(conn, bars)
                print(f"{d}: {len(bars)} bars")
        d += timedelta(days=1)


def cmd_replay(args) -> None:
    from .data.base import get_market_data
    from .scan import run_scan
    from . import store

    md = get_market_data()
    det = _detector()
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    with db.get_engine().begin() as conn:
        for d in store.trading_days(conn, start, end):
            res = run_scan(conn, md, det, d, mode="replay", fetch=False, write_ledger=False)
            print(f"{d}: {len(res.verdicts)} candidates, {len(res.flagged)} flagged")
        outcomes.update_outcomes(conn)


def cmd_outcomes(args) -> None:
    with db.get_engine().begin() as conn:
        print(f"{outcomes.update_outcomes(conn)} outcomes recorded")


def cmd_sec_import(args) -> None:
    from .sec_feeds import import_all
    with db.get_engine().begin() as conn:
        print(import_all(conn))


def cmd_collect(args) -> None:
    from .creators.collect import collect_all
    with db.get_engine().begin() as conn:
        print(f"{collect_all(conn)} new items")


def cmd_track(args) -> None:
    from .creators.run import run_tracker
    with db.get_engine().begin() as conn:
        print(run_tracker(conn))


def cmd_extract(args) -> None:
    from .creators.extract import extract_pending
    with db.get_engine().begin() as conn:
        print(f"{extract_pending(conn, limit=args.limit)} claims added to the review queue")


def cmd_export_calls(args) -> None:
    import json
    from .creators.reviews import export_calls
    with db.get_engine().begin() as conn:
        rows = export_calls(conn)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"{len(rows)} calls written to {args.out}")


def cmd_verify(args) -> None:
    problems = ledger.verify()
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print("All ledger files match their fingerprints.")


def cmd_check_detector(args) -> None:
    from .detector.check import check
    problems = check(_detector())
    print("\n".join(problems) if problems else "Detector passed the checks.")
    sys.exit(1 if problems else 0)


def cmd_demo(args) -> None:
    from .demo import build_demo
    build_demo(days=args.days)


def cmd_serve(args) -> None:
    import uvicorn
    uvicorn.run("tipcheck.web.app:app", host=args.host, port=args.port, reload=args.reload)


def cmd_study(args) -> None:
    from datetime import date, timedelta
    from pathlib import Path

    from .data.massive import MassiveData
    from .study import StudyData, load_splits, run_study
    from .study_cases import CASES

    massive = MassiveData()
    splits = load_splits(massive, date.today() - timedelta(days=730), date.today())
    md = StudyData(massive, splits)
    cases = CASES
    if args.cases:
        want = {t.strip().upper() for t in args.cases.split(",")}
        cases = [c for c in CASES if c["ticker"] in want]
    control_conn = None
    if args.control > 0:
        eng = db.get_engine()
        control_conn = eng.connect()
    run_study(md, _detector(), Path(args.out), control_conn=control_conn,
              control_n=args.control, cases=cases, log=lambda m: print(m, flush=True))
    print((Path(args.out) / "README.md").read_text())


def cmd_build(args) -> None:
    from pathlib import Path
    from .creators.reviews import apply_reviews
    from .web.build import build
    # Reviews committed since the last nightly run show up on this build, not a day later.
    with db.get_engine().begin() as conn:
        print(f"{apply_reviews(conn)} call reviews applied")
    build(Path(args.out), live_news=not args.no_news)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="tipcheck")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan"); s.add_argument("--date"); s.set_defaults(fn=cmd_scan)
    s = sub.add_parser("backfill"); s.add_argument("--days", type=int, default=80); s.set_defaults(fn=cmd_backfill)
    s = sub.add_parser("replay"); s.add_argument("--start", required=True); s.add_argument("--end", required=True)
    s.set_defaults(fn=cmd_replay)
    sub.add_parser("outcomes").set_defaults(fn=cmd_outcomes)
    sub.add_parser("sec-import").set_defaults(fn=cmd_sec_import)
    sub.add_parser("collect").set_defaults(fn=cmd_collect)
    sub.add_parser("track").set_defaults(fn=cmd_track)
    s = sub.add_parser("extract"); s.add_argument("--limit", type=int, default=50); s.set_defaults(fn=cmd_extract)
    s = sub.add_parser("export-calls"); s.add_argument("--out", default="calls.json"); s.set_defaults(fn=cmd_export_calls)
    sub.add_parser("verify-ledger").set_defaults(fn=cmd_verify)
    sub.add_parser("check-detector").set_defaults(fn=cmd_check_detector)
    s = sub.add_parser("demo"); s.add_argument("--days", type=int, default=260); s.set_defaults(fn=cmd_demo)
    s = sub.add_parser("serve"); s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000); s.add_argument("--reload", action="store_true")
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("study"); s.add_argument("--out", default="study")
    s.add_argument("--control", type=int, default=120); s.add_argument("--cases", default="")
    s.set_defaults(fn=cmd_study)
    s = sub.add_parser("build"); s.add_argument("--out", default="_site")
    s.add_argument("--no-news", action="store_true"); s.set_defaults(fn=cmd_build)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
