"""Collect new posts and episodes from tracked creators through public feeds.

Supported now: any RSS or Atom feed, which covers podcasts, Substack and most newsletters,
YouTube channels (https://www.youtube.com/feeds/videos.xml?channel_id=...: titles and
descriptions only; YouTube does not let other people's transcripts be downloaded through its
API) and Reddit users (https://www.reddit.com/user/<name>/submitted.rss). X needs its paid
API and is left as a manual source. Podcast audio is transcribed separately (transcribe.py).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape

import httpx
from sqlalchemy import select
from sqlalchemy.engine import Connection

from .. import db

ATOM = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"
TAG = re.compile(r"<[^>]+>")


def _date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return parsedate_to_datetime(text).date()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _clean(html: str | None) -> str:
    return " ".join(unescape(TAG.sub(" ", html or "")).split())


def parse_feed(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    items = []
    for it in root.iter("item"):  # RSS 2.0
        enclosure = it.find("enclosure")
        items.append({
            "url": (it.findtext("link") or (enclosure.get("url") if enclosure is not None else "") or "").strip(),
            "title": _clean(it.findtext("title")),
            "published": _date(it.findtext("pubDate")),
            "text": _clean(it.findtext("description")),
            "audio": enclosure.get("url") if enclosure is not None and "audio" in (enclosure.get("type") or "") else None,
        })
    for e in root.iter(f"{ATOM}entry"):  # Atom (YouTube, Reddit)
        link = e.find(f"{ATOM}link")
        group = e.find(f"{MEDIA}group")
        desc = group.findtext(f"{MEDIA}description") if group is not None else None
        items.append({
            "url": link.get("href") if link is not None else "",
            "title": _clean(e.findtext(f"{ATOM}title")),
            "published": _date(e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated")),
            "text": _clean(desc or e.findtext(f"{ATOM}content") or e.findtext(f"{ATOM}summary")),
            "audio": None,
        })
    return [i for i in items if i["url"]]


# Feeds that mix one creator's items with other stories: keep only titles with this word.
TITLE_FILTERS = {"https://www.cnbc.com/id/15839215/device/rss/rss.html": "cramer"}


def collect_all(conn: Connection, client: httpx.Client | None = None) -> int:
    client = client or httpx.Client(timeout=30, follow_redirects=True,
                                    headers={"User-Agent": "tipcheck-collector/0.1"})
    new = 0
    sources = conn.execute(select(db.creator_sources).where(
        db.creator_sources.c.kind.in_(["rss", "youtube", "reddit"]))).all()
    for src in sources:
        try:
            resp = client.get(src.url)
            resp.raise_for_status()
            items = parse_feed(resp.text)
        except (httpx.HTTPError, ET.ParseError) as exc:
            print(f"skip {src.url}: {exc}")
            continue
        must = TITLE_FILTERS.get(src.url)
        for it in items:
            if must and must not in it["title"].lower():
                continue
            if conn.execute(select(db.creator_items.c.id).where(db.creator_items.c.url == it["url"])).first():
                continue
            conn.execute(db.creator_items.insert().values(
                creator_id=src.creator_id, url=it["url"], title=it["title"][:400],
                published=it["published"] or date.today(), text=it["text"], audio_url=it["audio"],
            ))
            new += 1
        conn.execute(db.creator_sources.update().where(db.creator_sources.c.id == src.id)
                     .values(last_checked=datetime.now(timezone.utc)))
    return new
