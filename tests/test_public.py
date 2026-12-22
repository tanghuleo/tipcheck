"""No Yahoo Finance headline text in the public record or on the site."""
import json
from datetime import date

import pytest

from tipcheck import ledger, public
from tipcheck.detector.base import Signal, Verdict

YAHOO = {"date": "2026-12-18", "source": "Yahoo Finance", "title": "Acme to be bought for $2 a share", "counts": True}
WIRE = {"date": "2026-12-18", "source": "GlobeNewswire Inc.", "title": "Acme reports results", "counts": True}


def verdict(explaining, detail):
    return Verdict(ticker="ACME", day=date(2026, 12, 18), score=40, version="t",
                   signals=[Signal("catalyst", "Real news found", False, -35, detail)],
                   news_explains=True, explaining_news=explaining, news_seen=[YAHOO, WIRE])


def test_news_seen_drops_only_yahoo_titles():
    out = public.news_seen([YAHOO, WIRE])
    assert out == [{k: v for k, v in YAHOO.items() if k != "title"}, WIRE]
    assert "title" in YAHOO  # the input is left alone


def test_site_verdict_names_the_source_instead_of_quoting_yahoo():
    v = public.verdict(verdict([YAHOO["title"]], YAHOO["title"][:20]))
    assert v.explaining_news == ["a Yahoo Finance headline from December 18"]
    assert v.signals[0].detail == "a Yahoo Finance headline from December 18"
    assert "Acme" not in json.dumps([n for n in v.news_seen if n["source"] == "Yahoo Finance"])


def test_site_verdict_keeps_quotable_headlines_and_hides_unknown_ones():
    v = public.verdict(verdict([WIRE["title"], "something not in the list"], WIRE["title"]))
    assert v.explaining_news == [WIRE["title"], "a headline from the last 7 days"]
    assert v.signals[0].detail == WIRE["title"]


def test_redaction_keeps_the_proof(tmp_path):
    payload = {"date": "2026-12-18", "scores": [{"ticker": "ACME", "score": 40, "news_seen": [YAHOO, WIRE]}]}
    path, digest = ledger.write_day(date(2026, 12, 18), "t-1", payload, tmp_path)

    def strip(p):
        for s in p["scores"]:
            s["news_seen"] = public.news_seen(s["news_seen"])
        return p

    old, new = ledger.redact(path, strip, "removed headline text", date(2026, 12, 22))
    assert old == digest and new != digest
    assert digest in (tmp_path / "t-1" / "SHA256SUMS").read_text()  # the original fingerprint stays
    assert "Acme to be bought" not in path.read_text()
    assert ledger.verify(tmp_path) == []
    path.write_bytes(path.read_bytes().replace(b'"score":40', b'"score":41'))
    assert ledger.verify(tmp_path)  # any other change is still caught


def test_redaction_refuses_to_change_scores(tmp_path):
    path, _ = ledger.write_day(date(2026, 12, 18), "t-1", {"scores": [{"ticker": "ACME", "score": 40}]}, tmp_path)

    def bump(p):
        p["scores"][0]["score"] = 99
        return p

    with pytest.raises(RuntimeError):
        ledger.redact(path, bump, "no", date(2026, 12, 22))
    assert ledger.verify(tmp_path) == []
