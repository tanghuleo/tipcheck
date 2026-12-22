from datetime import date

from sqlalchemy import func, select

from tipcheck import db, ledger, stats
from tipcheck.creators.extract import pattern_claims
from tipcheck.creators.collect import parse_feed
from tipcheck.data.sample import SampleMarket
from tipcheck.detector.check import check
from tipcheck.detector.reference import ReferenceDetector
from tipcheck.detector.core import CoreDetector, to_site_score
from tipcheck.sec_feeds import match_tickers, parse_suspensions_rss


def test_detector_passes_checks():
    assert check(ReferenceDetector(), SampleMarket(days=100, n_stocks=60, seed=5), samples=120) == []


def test_core_detector_passes_checks():
    assert check(CoreDetector(), SampleMarket(days=100, n_stocks=60, seed=5), samples=120) == []


def test_raw_levels_land_on_site_thresholds():
    # WATCH 20 -> warn line, PUMP 45 -> flag line, DUMP NOW 70 -> 80
    assert (to_site_score(20), to_site_score(45), to_site_score(70)) == (35, 60, 80)
    assert to_site_score(0) == 0 and to_site_score(500) == 100


def test_core_real_news_never_flags():
    from datetime import timedelta
    from tipcheck.data.base import Bar, NewsItem
    from tipcheck.detector.base import StockContext
    d0 = date(2026, 1, 2)
    bars = [Bar("X1AB", d0 + timedelta(days=i), 2, 2.05, 1.95, 2.0, 10_000) for i in range(40)]
    spike = Bar("X1AB", d0 + timedelta(days=40), 2.0, 6.5, 2.0, 5.0, 900_000)
    news = [NewsItem("X1AB", spike.date, "X1AB agrees to be acquired at a 150% premium", "wire")]
    quiet = CoreDetector().score(StockContext("X1AB", spike.date, bars + [spike], 20e6, 4e6))
    newsy = CoreDetector().score(StockContext("X1AB", spike.date, bars + [spike], 20e6, 4e6, news=news))
    assert quiet.flagged and quiet.score == 100
    assert not newsy.flagged and newsy.news_explains


def _ctx(ticker, closes, vols, cap=20e6, shares=4e6, **kw):
    from datetime import timedelta
    from tipcheck.data.base import Bar
    from tipcheck.detector.base import StockContext
    d0 = date(2026, 1, 2)
    bars = [Bar(ticker, d0 + timedelta(days=i), c, c * 1.02, c * 0.98, c, v)
            for i, (c, v) in enumerate(zip(closes, vols))]
    return StockContext(ticker, bars[-1].date, bars, cap, shares, **kw)


def test_core_skips_warrants_and_funds():
    closes, vols = [2.0] * 40 + [5.0], [10_000] * 40 + [900_000]
    assert CoreDetector().score(_ctx("ABCDW", closes, vols)).score == 0
    assert CoreDetector().score(_ctx("X1AB", closes, vols, security_type="ETF")).score == 0
    assert CoreDetector().score(_ctx("X1AB", closes, vols, security_type="CS")).flagged


def test_core_needs_volume_surge_to_flag():
    # A steady climb with only a little extra volume adds up small signs but is not a pump.
    closes = [2.0] * 35 + [2.1, 2.3, 2.6, 2.9, 3.2, 3.5]
    vols = [100_000] * 35 + [100_000, 110_000, 200_000, 250_000, 300_000, 320_000]
    v = CoreDetector().score(_ctx("X1AB", closes, vols))
    assert v.rel_volume < 5 and not v.flagged
    assert any(s.key == "gate" for s in v.signals)


def test_core_large_companies_are_not_flagged():
    closes, vols = [2.0] * 40 + [5.0], [10_000] * 40 + [900_000]
    v = CoreDetector().score(_ctx("X1AB", closes, vols, cap=2e9, shares=4e8))
    assert v.score == 59 and not v.flagged


def _news(ticker, day, title, kind="news", tags=()):
    from tipcheck.data.base import NewsItem
    return NewsItem(ticker, day, title, "wire", kind=kind, tags=tuple(tags))


def test_core_reads_results_permits_and_buyouts():
    # The three missed headlines from the December 18 review now count as real news.
    closes, vols = [2.0] * 40 + [5.0], [10_000] * 40 + [900_000]
    for title in ("Tokyo Lifestyle Co., Ltd. Reports First Six Months of Fiscal Year 2027 Financial Results",
                  "Paramount Gold Achieves Historic Permitting Milestone at the Grassy Mountain Gold Project",
                  "FFBW and TruStone sign definitive agreement"):
        ctx = _ctx("X1AB", closes, vols)
        ctx.news = [_news("X1AB", ctx.day, title)]
        v = CoreDetector().score(ctx)
        assert v.news_explains and not v.flagged, title
        assert v.news_seen and v.news_seen[0]["counts"]
    ctx = _ctx("X1AB", closes, vols)
    ctx.news = [_news("X1AB", ctx.day, "DEFM14A filed", kind="filing", tags=["DEFM14A"])]
    assert CoreDetector().score(ctx).news_explains


def test_core_reverse_split_and_share_sale_add_points():
    from datetime import timedelta
    closes, vols = [2.0] * 40 + [2.5], [10_000] * 40 + [80_000]
    base = CoreDetector().score(_ctx("X1AB", closes, vols, reverse_split_known=True, share_sales=[]))
    ctx = _ctx("X1AB", closes, vols, reverse_split_known=True)
    ctx.reverse_split = ctx.day - timedelta(days=90)
    ctx.share_sales = [_news("X1AB", ctx.day - timedelta(days=30), "424B5 filed", kind="filing", tags=["424B5"])]
    v = CoreDetector().score(ctx)
    fired = {s.key for s in v.signals if s.fired}
    assert {"reverse_split", "share_sale"} <= fired and v.score > base.score
    # A split more than a year old and a sale outside 120 days don't count.
    ctx.reverse_split = ctx.day - timedelta(days=400)
    ctx.share_sales = [_news("X1AB", ctx.day - timedelta(days=200), "424B5 filed", kind="filing", tags=["424B5"])]
    assert CoreDetector().score(ctx).score == base.score
    # Unknown (no data source) adds no signal at all.
    assert not any(s.key in {"reverse_split", "share_sale"}
                   for s in CoreDetector().score(_ctx("X1AB", closes, vols)).signals)


def test_core_bounce_after_crash_is_not_flagged():
    # Like TVGN: fell over 80% in two weeks, then jumped 31% on a volume surge.
    closes = [10.0] * 30 + [9.0, 7.0, 5.0, 3.5, 2.5, 2.0, 1.8, 1.6, 1.5, 1.4, 1.84]
    vols = [20_000] * 40 + [400_000]
    v = CoreDetector().score(_ctx("X1AB", closes, vols))
    assert not v.flagged and any(s.key == "gate" and "bounce" in s.detail for s in v.signals)


def test_core_holds_flag_when_news_source_fails():
    closes, vols = [2.0] * 40 + [5.0], [10_000] * 40 + [900_000]
    ctx = _ctx("X1AB", closes, vols)
    ctx.news = [_news("X1AB", ctx.day, "Massive news failed: timeout", kind="error")]
    v = CoreDetector().score(ctx)
    assert not v.flagged and not v.news_checked


def test_core_ignores_vote_results():
    closes, vols = [2.0] * 40 + [5.0], [10_000] * 40 + [900_000]
    ctx = _ctx("X1AB", closes, vols)
    ctx.news = [_news("X1AB", ctx.day, "X1AB Announces Voting Results of its 2026 Annual General Meeting")]
    v = CoreDetector().score(ctx)
    assert v.flagged and not v.news_explains and v.news_seen and not v.news_seen[0]["counts"]


def test_core_repeat_spike_after_pump_is_not_a_bounce():
    # Like WFF: quiet, spiked, sold off, spiked again. Still far above a month ago.
    closes = [0.25] * 30 + [0.25, 0.8, 0.6, 0.5, 0.45, 0.4, 0.35, 0.3, 0.3, 0.3, 0.6]
    vols = [50_000] * 40 + [2_000_000]
    v = CoreDetector().score(_ctx("X1AB", closes, vols))
    assert v.flagged and not any("bounce" in s.detail for s in v.signals if s.key == "gate")


def test_core_optional_source_failure_does_not_hold():
    closes, vols = [2.0] * 40 + [5.0], [10_000] * 40 + [900_000]
    ctx = _ctx("X1AB", closes, vols)
    ctx.news = [_news("X1AB", ctx.day, "Yahoo headlines failed", kind="error", tags=["optional"])]
    v = CoreDetector().score(ctx)
    assert v.flagged and not v.news_checked


def test_yahoo_feed_parsing():
    import httpx
    from tipcheck.data.yahoo import YahooHeadlines
    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel>
      <item><title>X1AB Reports Half-Year Financial Results</title><pubDate>Fri, 18 Dec 2026 11:00:00 +0000</pubDate><link>https://example.com/a</link></item>
      <item><title>Old story</title><pubDate>Fri, 10 Jul 2026 10:00:00 +0000</pubDate></item>
    </channel></rss>"""
    y = YahooHeadlines(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=rss))))
    items = y.news("X1AB", date(2026, 12, 11), date(2026, 12, 18))
    assert [n.title for n in items] == ["X1AB Reports Half-Year Financial Results"]
    bad = YahooHeadlines(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429))))
    err = bad.news("X1AB", date(2026, 12, 11), date(2026, 12, 18))
    assert err[0].kind == "error" and "optional" in err[0].tags


def test_sample_tickers_are_never_real_format():
    m = SampleMarket(days=80, n_stocks=50, seed=2)
    assert all(any(ch.isdigit() for ch in s.ticker) for s in m.stocks)


def test_scan_writes_scores_and_ledger(demo_engine):
    with demo_engine.connect() as c:
        scans = c.execute(select(func.count()).select_from(db.scans)).scalar()
        flagged = c.execute(select(func.count()).select_from(db.scores).where(db.scores.c.flagged.is_(True))).scalar()
        control = c.execute(select(func.count()).select_from(db.scores).where(db.scores.c.score < 35)).scalar()
    assert scans == 100
    assert flagged > 5 and control > 5
    from tipcheck import demo
    assert ledger.verify(demo.DEMO_LEDGER) == []


def test_ledger_refuses_to_rewrite(tmp_path):
    ledger.write_day(date(2027, 1, 4), "t-1", {"a": 1}, tmp_path)
    ledger.write_day(date(2027, 1, 4), "t-1", {"a": 1}, tmp_path)  # same content is fine
    try:
        ledger.write_day(date(2027, 1, 4), "t-1", {"a": 2}, tmp_path)
    except RuntimeError:
        pass
    else:
        raise AssertionError("rewrote a ledger file")
    f = tmp_path / "t-1" / "2027" / "2027-01-04.json"
    f.write_text("tampered")
    assert ledger.verify(tmp_path)


def test_scoreboard_separates_groups(demo_engine):
    with demo_engine.connect() as c:
        sb = stats.scoreboard(c, 10)
    assert sb.flagged.n > 0 and sb.control.n > 0
    assert sb.flagged.median_ret < sb.control.median_ret


def test_episode_dedupe():
    rows = [{"ticker": "A1BC", "scan_date": date(2027, 1, d)} for d in (4, 5, 6, 28)]
    assert len(stats.first_in_episode(rows)) == 2


def test_pattern_claims():
    found = pattern_claims("I'm loading up on $ABCD before earnings. $EFG looks overvalued, I'd sell.")
    assert {(c["ticker"], c["direction"]) for c in found} == {("ABCD", "up"), ("EFG", "down")}


def test_parse_feeds():
    rss = """<rss><channel><item><title>Ep 12: $ABCD</title><link>https://x.test/12</link>
    <pubDate>Mon, 04 Jan 2027 10:00:00 GMT</pubDate><description>&lt;p&gt;Buy $ABCD&lt;/p&gt;</description>
    <enclosure url="https://x.test/12.mp3" type="audio/mpeg"/></item></channel></rss>"""
    items = parse_feed(rss)
    assert items[0]["audio"] == "https://x.test/12.mp3" and items[0]["text"] == "Buy $ABCD"
    atom = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/"><entry>
    <title>Video</title><link href="https://y.test/v"/><published>2027-01-05T00:00:00+00:00</published>
    <media:group><media:description>$EFG to the moon</media:description></media:group></entry></feed>"""
    assert parse_feed(atom)[0]["text"] == "$EFG to the moon"


def test_suspension_parsing_and_matching():
    rss = """<rss><channel><item><title>Example Holdings Ltd.</title><link>https://sec.test/1</link>
    <pubDate>Wed, 14 Oct 2026 00:00:00 GMT</pubDate></item></channel></rss>"""
    s = parse_suspensions_rss(rss)[0]
    assert s["date"] == date(2026, 10, 14)
    assert match_tickers({"EXMP": "EXAMPLE HOLDINGS LTD", "OTHR": "Other Co"}, s["company"]) == "EXMP"
    assert match_tickers({"EXMP": "Example Systems"}, s["company"]) is None



def test_sec_import_matches_delisted_names_from_scan_list(tmp_path, monkeypatch):
    import httpx
    from sqlalchemy import create_engine
    from tipcheck import sec_feeds

    rss = """<rss><channel><item><title>Gone Away Holdings Limited</title><link>https://sec.test/s1</link>
    <pubDate>Wed, 14 Oct 2026 00:00:00 GMT</pubDate></item></channel></rss>"""
    page = '<a href="/enforcement-litigation/distributions-harmed-investors/x">Someone Else</a>'

    def handler(req):
        if req.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json={"0": {"ticker": "AAPL", "title": "Apple Inc."}})
        if req.url.path.endswith("/rss"):
            return httpx.Response(200, text=rss)
        return httpx.Response(200, text=page)

    monkeypatch.setattr(sec_feeds, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    eng = create_engine(f"sqlite:///{tmp_path / 'sec.db'}")
    db.metadata.create_all(eng)
    with eng.begin() as conn:
        assert sec_feeds.import_all(conn)["suspension"] == 1
        row = conn.execute(select(db.events.c.ticker)).one()
        assert row.ticker is None  # not in the SEC's list, not yet in the scan's
        conn.execute(db.tickers.insert().values(ticker="GONE", name="GONE AWAY HOLDINGS LTD"))
        assert sec_feeds.import_all(conn).get("matched_later") == 1
        assert conn.execute(select(db.events.c.ticker)).one().ticker == "GONE"

PSU_SAMPLE = (
    "This is a paid advertisement. PSU Media LLC has been compensated three thousand dollars ($3,000 USD) "
    "by Awareness Media Solutions, LLC for promotional media related to Quantum Cyber N.V. (NASDAQ: QUCY), "
    "to run from 11-29-2026 through 11-30-2026. PSU Media LLC and Awareness Media Solutions, LLC are under "
    "common ownership. The $3,000 received by PSU Media LLC is part of eighteen thousand dollars ($18,000 USD) "
    "that Awareness Media Solutions, LLC received from Empire Market Ventures, LLC for the same QUCY campaign."
)
BIGTIME_SAMPLE = (
    "Compensation Disclosure: The owner of this website has been compensated $1500.00 by TD Media LLC for a "
    "3-day Awareness Campaign from 5/1/23-5/3/23 for Surge Battery Metals Inc. (OTC: NILIF). "
    "BigTimePennyStocks.com received $33,500 for 28 days (08/07/23-09/03/23) of advertising, branding, "
    "marketing, investor relations and social media services from Cambridge Consulting on EPAZ."
)


def test_disclosure_parsing():
    from tipcheck.creators.disclosures import parse_disclosures
    psu = parse_disclosures(PSU_SAMPLE)
    assert [(c["ticker"], c["amount"], c["start"], c["end"]) for c in psu] == \
        [("QUCY", 3000.0, date(2026, 11, 29), date(2026, 11, 30))]
    assert psu[0]["payer"] == "Awareness Media Solutions, LLC"
    bt = parse_disclosures(BIGTIME_SAMPLE)
    assert [(c["ticker"], c["amount"], c["start"]) for c in bt] == \
        [("NILIF", 1500.0, date(2023, 5, 1)), ("EPAZ", 33500.0, date(2023, 8, 7))]
    assert parse_disclosures("We may be compensated for some links. $5 off today.") == []


def test_tracker_roster_and_disclosures(tmp_path):
    import httpx
    from sqlalchemy import select
    from tipcheck.creators.disclosures import collect_disclosures
    from tipcheck.creators.extract import extract_pending
    from tipcheck.creators.roster import ROSTER, seed_roster
    eng = db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    with eng.begin() as conn:
        assert seed_roster(conn) == len(ROSTER)
        assert seed_roster(conn) == 0  # idempotent
        client = httpx.Client(transport=httpx.MockTransport(
            lambda r: httpx.Response(200, text=f"<html><body><p>{PSU_SAMPLE}</p></body></html>")
            if "pennystocksunited" in str(r.url) else httpx.Response(503)))
        today = date(2026, 12, 21)
        assert collect_disclosures(conn, client, today) == 1
        assert collect_disclosures(conn, client, today) == 0  # same campaign isn't added twice
        assert collect_disclosures(conn, client, date(2027, 12, 1)) == 0  # too old to score
        call = conn.execute(select(db.calls)).one()
        assert (call.ticker, call.status, call.extracted_by) == ("QUCY", "pending", "disclosure")
        # Community posts are kept but never turned into calls.
        cid = conn.execute(select(db.creators.c.id).where(db.creators.c.slug == "r-pennystocks")).scalar()
        conn.execute(db.creator_items.insert().values(
            creator_id=cid, url="https://reddit.example/1", title="$ABCD to the moon, buying more",
            published=date(2026, 12, 18), text=""))
        assert extract_pending(conn) == 0


def test_promoter_cards_need_ten_calls():
    from datetime import date
    from tipcheck.creators.score import CallResult, ReportCard, is_public

    def calls(n, measured=True):
        return [CallResult(i, "X", "up", date(2026, 1, 1), "", "", excess=0.01 if measured else None)
                for i in range(n)]
    assert not is_public(ReportCard({"platform": "Podcast"}, calls(9)))
    assert is_public(ReportCard({"platform": "Podcast"}, calls(10)))
    assert not is_public(ReportCard({"platform": "Podcast"}, calls(9) + calls(30, measured=False)))
    assert not is_public(ReportCard({"platform": "community"}, calls(50)))


def test_investor_relations_features_become_calls(tmp_path):
    from sqlalchemy import select
    from tipcheck.creators.extract import extract_features, extract_pending
    from tipcheck.creators.roster import seed_roster
    eng = db.get_engine(f"sqlite:///{tmp_path / 'f.db'}")
    with eng.begin() as conn:
        seed_roster(conn)
        ir = conn.execute(select(db.creators.c.id).where(db.creators.c.slug == "smallcapvoice")).scalar()
        pod = conn.execute(select(db.creators.c.id).where(db.creators.c.slug == "insider-financial")).scalar()
        for cid, url in ((ir, "https://x.example/ir"), (pod, "https://x.example/pod")):
            conn.execute(db.creator_items.insert().values(
                creator_id=cid, url=url, title="Sky Quarry (NASDAQ: SKYQ) CEO interview",
                published=date(2026, 12, 18), text="Reopening Nevada's only refinery."))
        assert extract_pending(conn) == 0  # no cashtag calls
        assert extract_features(conn) == 1
        assert extract_features(conn) == 0  # once per item and ticker
        call = conn.execute(select(db.calls)).one()
        assert (call.creator_id, call.ticker, call.extracted_by) == (ir, "SKYQ", "feature")


def test_feed_retry_and_youtube_playlist_fallback():
    import httpx
    from tipcheck.creators.collect import fetch_feed
    xml = b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
    seen = []

    def flaky(req):
        seen.append(str(req.url))
        if "channel_id" in str(req.url):
            return httpx.Response(503)
        return httpx.Response(200, content=xml)
    client = httpx.Client(transport=httpx.MockTransport(flaky))
    resp = fetch_feed(client, "https://www.youtube.com/feeds/videos.xml?channel_id=UCabc-1", waits=(0, 0))
    assert resp.status_code == 200
    assert len(seen) == 4 and seen[-1].endswith("playlist_id=UUabc-1")

    calls = []
    def once(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else httpx.Response(200, content=xml)
    assert fetch_feed(httpx.Client(transport=httpx.MockTransport(once)), "https://example.com/feed", waits=(0, 0)).status_code == 200

    gone = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    try:
        fetch_feed(gone, "https://example.com/feed", waits=(0, 0))
        assert False
    except httpx.HTTPStatusError:
        pass
