"""The historical study replays a case point in time and finds the collapse."""
from datetime import date, datetime, time, timedelta, timezone

from tipcheck import db, store
from tipcheck.data.base import Bar
from tipcheck.detector.base import load_detector
from tipcheck.study import StudyData, control_sample, find_collapse, run_study


def _series(ticker: str, start: date, closes: list[float], vols: list[float]) -> list[Bar]:
    out, d = [], start
    for c, v in zip(closes, vols):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(Bar(ticker, d, c, c * 1.02, c * 0.98, c, v))
        d += timedelta(days=1)
    return out


def _pump(ticker: str = "PUMP", tail: int = 10) -> list[Bar]:
    closes = [4.0] * 100 + [5.2, 6.8, 8.8, 11.5, 15.0, 14.0, 14.5, 4.0, 2.0, 1.5] + [1.4] * tail
    vols = [200_000] * 100 + [3_000_000] * 7 + [5_000_000] * 3 + [300_000] * tail
    return _series(ticker, date(2025, 3, 3), closes, vols)


class FakeMassive:
    def __init__(self, bars: list[Bar]) -> None:
        self.bars = bars
        self.edgar = None
        self.yahoo = object()
        self.calls: list[str] = []

    def _get(self, path: str, params: dict | None = None) -> dict:
        self.calls.append(path)
        if path.startswith("/v2/aggs/ticker/"):
            t = path.split("/")[4]
            return {"results": [
                {"t": int(datetime.combine(b.date, time(4), tzinfo=timezone.utc).timestamp() * 1000),
                 "o": b.open, "h": b.high, "l": b.low, "c": b.close, "v": b.volume}
                for b in self.bars if b.ticker == t]}
        if path.startswith("/v3/reference/tickers/"):
            return {"results": {"name": "Pump Co", "type": "CS",
                                "share_class_shares_outstanding": 5_000_000}}
        return {}

    def news(self, ticker, start, end):  # noqa: ANN001
        return []

    def share_sales(self, ticker, start, end):  # noqa: ANN001
        return []


def test_find_collapse():
    bars = _pump()
    col = find_collapse(bars, bars[-1].date)
    assert col.peak_close == 15.0
    assert col.day == bars[107].date  # 14.5 -> 4.0


def test_case_replay_warns_before_collapse(tmp_path):
    bars = _pump()
    md = StudyData(FakeMassive(bars), splits={})
    assert md.m.yahoo is None  # current-only headlines are never used
    case = {"ticker": "PUMP", "company": "Pump Co", "ref": bars[109].date.isoformat(),
            "ref_kind": "test", "action": "test", "source": "https://example.com"}
    out = run_study(md, load_detector("core"), tmp_path / "study", cases=[case], log=lambda m: None)
    r = out["cases"][0]
    assert r["status"] == "scored"
    assert all(date.fromisoformat(d["date"]) < bars[107].date for d in r["days"])
    w = r["first_warning"]
    assert w and w["trading_days_before_collapse"] >= 1
    assert out["summary"]["warned"] == 1
    assert (tmp_path / "study" / "README.md").read_text().startswith("# Historical test")


def test_young_stock_is_reported_not_scored(tmp_path):
    closes = [4.0] * 5 + [6.0, 9.0, 13.0, 3.0, 2.0] + [2.0] * 5
    vols = [100_000] * 5 + [4_000_000] * 5 + [200_000] * 5
    bars = _series("NEWIPO", date(2025, 4, 1), closes, vols)
    md = StudyData(FakeMassive(bars), splits={})
    case = {"ticker": "NEWIPO", "company": "New IPO", "ref": bars[9].date.isoformat(),
            "ref_kind": "test", "action": "test", "source": "https://example.com"}
    out = run_study(md, load_detector("core"), tmp_path / "s", cases=[case], log=lambda m: None)
    assert out["cases"][0]["status"].startswith("spiked only in its first 30")
    assert out["summary"]["missed_young"] == 1


def test_control_sample_scores_ordinary_spikes(tmp_path):
    eng = db.get_engine(f"sqlite:///{tmp_path / 'c.db'}")
    bars = _pump("AAA", tail=40) + _pump("BBB", tail=40)
    md = StudyData(FakeMassive(bars), splits={})
    with eng.begin() as conn:
        for d in sorted({b.date for b in bars}):
            store.upsert_bars(conn, [b for b in bars if b.date == d])
        ctl = control_sample(conn, md, load_detector("core"), n=50, exclude={"BBB"})
    assert ctl["rows"] and all(r["ticker"] == "AAA" for r in ctl["rows"])
    assert any(r["halved"] for r in ctl["rows"])


def test_summary_keeps_early_data_cases_that_were_scored():
    from tipcheck.study import summarize
    warned = {"first_warning": {"trading_days_before_collapse": 10, "before_peak": True}, "first_flag": None}
    cases = [
        {"status": "scored", "data_limited": True, **warned},
        {"status": "never passed the candidate screen", "data_limited": False,
         "first_warning": None, "first_flag": None},
        {"status": "not testable: the free plan's two years of prices start too close to the run-up",
         "data_limited": True, "first_warning": None, "first_flag": None},
    ]
    s = summarize(cases, None)
    assert s["with_prices"] == 2 and s["warned"] == 1 and s["not_testable"] == 1
