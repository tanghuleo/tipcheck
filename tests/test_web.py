from fastapi.testclient import TestClient
from sqlalchemy import select

from tipcheck import db


def client(demo_engine):
    from tipcheck.web import app as appmod
    appmod._cache.clear()
    return TestClient(appmod.app)


def flagged_ticker(eng):
    with eng.connect() as c:
        return c.execute(select(db.scores.c.ticker).where(db.scores.c.flagged.is_(True))).scalar()


def test_pages_load(demo_engine):
    c = client(demo_engine)
    t = flagged_ticker(demo_engine)
    for url in ["/", f"/stock/{t}", "/flagged", "/scoreboard", "/scoreboard?h=5", "/method", "/tip",
                "/promoters", "/about", "/manifest.webmanifest", "/sw.js", "/sitemap.xml", f"/card/{t}.png",
                "/icons/512.png", "/robots.txt"]:
        r = c.get(url)
        assert r.status_code == 200, url
    assert c.get("/stock/ZZZZ9").status_code == 404
    assert c.get("/check?t=%24" + t.lower(), follow_redirects=False).headers["location"] == f"/stock/{t}"


def test_tip_flow_counts_once_per_device(demo_engine):
    c = client(demo_engine)
    t = flagged_ticker(demo_engine)
    first = c.post("/api/tip", json={"ticker": t, "channel": "group_chat"}).json()
    again = c.post("/api/tip", json={"ticker": t, "channel": "group_chat"}).json()
    assert first["counted"] is True and again["counted"] is False
    assert again["tips_this_week"] >= 1
    check = c.get(f"/api/check/{t}").json()
    assert check["known"] and check["level"] in {"pump", "warn", "clear"}
    assert c.post("/api/decision", json={"ticker": t, "was_planning": True, "still_planning": False, "amount": 200}).json()["ok"]
    assert c.post("/api/credit", json={"ticker": t, "handle": "bad handle!"}).status_code == 400
    assert c.post("/api/credit", json={"ticker": t, "handle": "early_bird"}).json()["ok"]


def test_message_text_is_never_sent():
    # The tip page's script must only post the ticker and channel.
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / "tipcheck/web/static/tip.js").read_text()
    body = js.split('fetch("/api/tip"')[1].split("})")[0]
    assert "msg" not in body and "ticker: t, channel: channel()" in body


def test_admin_requires_token(demo_engine):
    c = client(demo_engine)
    assert c.get("/admin/review").status_code == 403
    r = c.get("/admin/review?token=test-token")
    assert r.status_code == 200


def test_static_build(demo_engine, tmp_path):
    import json
    from tipcheck.web import app as appmod
    from tipcheck.web.build import build
    appmod._cache.clear()
    out = tmp_path / "site"
    summary = build(out, live_news=False)
    t = flagged_ticker(demo_engine)
    for f in ["index.html", "flagged.html", "scoreboard.html", "scoreboard/5.html", "method.html", "tip.html",
              "about.html", "404.html", "check.html", "sitemap.xml", "manifest.webmanifest", "sw.js",
              f"stock/{t}.html", f"api/check/{t}.json", f"card/{t}.png", "icons/192.png", "static/site.css",
              "static/check.js"]:
        assert (out / f).exists(), f
    idx = json.loads((out / "api/index.json").read_text())
    assert summary["stock_pages"] > 0 and idx["stocks"]
    assert t not in idx["stocks"]  # flagged stocks get their own page, never the "clear" list
    assert all(v[2] < 35 for v in idx["stocks"].values())
    lv = json.loads((out / "api/levels.json").read_text())
    assert lv["as_of"] == idx["as_of"] and all(v[0] in ("warn", "pump") for v in lv["levels"].values())
    tip = (out / "tip.html").read_text()
    assert "window.TC_STATIC = true" in tip and 'id="decide"' not in tip and 'id="credit"' not in tip
    assert "/correction" not in (out / "about.html").read_text()
    assert 'rel="canonical"' not in (out / "404.html").read_text()
    assert json.loads((out / f"api/check/{t}.json").read_text())["flagged_dates"]
    # rendering goes back to normal afterwards
    assert not appmod.settings.static_site
