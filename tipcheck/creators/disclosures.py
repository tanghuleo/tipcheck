"""Read paid stock promoters' own compensation disclosures.

Paid promoters must say they were paid (Securities Act section 17(b)), and some list every
campaign: the ticker, the dates and the amount. Those statements are the most reliable
record of who promoted what and when, and showing them involves no judgment about motive.

Each disclosed campaign becomes a pending "call" (direction up, dated the campaign's first
day) with the promoter's own sentence as the quote. Like every call, it waits for review.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timezone
from html import unescape

import httpx
from sqlalchemy import select
from sqlalchemy.engine import Connection

from .. import db

TRIGGER = re.compile(r"\b(?:has been compensated|have been compensated|was compensated|"
                     r"expects to receive|will receive|received)\b", re.I)
AMOUNT = re.compile(r"\$\s?([\d,]+(?:\.\d{1,2})?)")
DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})\b")
TICKER_PATTERNS = [
    re.compile(r"\((?:NASDAQ|NYSE(?: American)?|NYSE MKT|OTC(?:QB|QX| ?Markets| ?Pink)?|CSE|TSXV?|CBOE)\s*:\s*([A-Z]{1,5})\)", re.I),
    re.compile(r"\bon ([A-Z]{2,5})\b(?=[.,;)\s]|$)"),
    re.compile(r"\bfrom ([A-Z]{2,5}) for\b"),
]
PAYER = re.compile(r"\b(?:by|from) ((?:[A-Z][\w&'.-]*[ ,]+){0,5}?(?:LLC|L\.L\.C\.|Inc\.?|Ltd\.?|Corp\.?|Consulting)"
                   r"(?: dba (?:[A-Z][\w&'.-]*\s?){1,4})?)")
TAG = re.compile(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", re.S | re.I)


def page_text(html: str) -> str:
    return " ".join(unescape(TAG.sub(" ", html)).split())


def _date(m: re.Match) -> date | None:
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def parse_disclosures(text: str) -> list[dict]:
    """Every campaign sentence that names a ticker, an amount and a start date."""
    starts = [m.start() for m in TRIGGER.finditer(text)]
    out, seen = [], set()
    for i, s in enumerate(starts):
        seg = text[s: starts[i + 1] if i + 1 < len(starts) else s + 500][:600]
        # The subject ("PSU Media LLC", "The owner of this website") sits just before the trigger.
        head = text[max(0, s - 80): s]
        head = head[head.rfind(". ") + 2:] if ". " in head else head
        sentence = (head + seg).strip()
        ticker = next((m.group(1).upper() for p in TICKER_PATTERNS if (m := p.search(seg))), None)
        amount = AMOUNT.search(seg)
        dates = [d for d in (_date(m) for m in DATE.finditer(seg)) if d]
        if not (ticker and amount and dates):
            continue
        key = (ticker, dates[0])
        if key in seen:
            continue
        seen.add(key)
        payer = PAYER.search(seg)
        out.append({
            "ticker": ticker,
            "amount": float(amount.group(1).replace(",", "")),
            "start": dates[0],
            "end": dates[1] if len(dates) > 1 and dates[1] >= dates[0] else dates[0],
            "payer": payer.group(1).strip() if payer else None,
            "sentence": sentence[:500],
        })
    return out


# Older campaigns are before the site's price history, so they couldn't be scored.
MAX_AGE_DAYS = 180


def collect_disclosures(conn: Connection, client: httpx.Client | None = None,
                        today: date | None = None) -> int:
    today = today or date.today()
    client = client or httpx.Client(timeout=30, follow_redirects=True,
                                    headers={"User-Agent": "tipcheck-collector/0.1"})
    added = 0
    sources = conn.execute(select(db.creator_sources).where(db.creator_sources.c.kind == "disclosure")).all()
    for src in sources:
        try:
            resp = client.get(src.url)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            print(f"skip {src.url}: {exc}")
            continue
        for c in parse_disclosures(page_text(resp.text)):
            if (today - c["start"]).days > MAX_AGE_DAYS or c["start"] > today:
                continue
            key = hashlib.sha1(f"{c['ticker']}|{c['start']}".encode()).hexdigest()[:12]
            url = f"{src.url}#{c['ticker']}-{c['start'].isoformat()}-{key}"
            if conn.execute(select(db.creator_items.c.id).where(db.creator_items.c.url == url)).first():
                continue
            title = f"Paid promotion of {c['ticker']}: ${c['amount']:,.0f}" + (f" from {c['payer']}" if c["payer"] else "")
            item_id = conn.execute(db.creator_items.insert().values(
                creator_id=src.creator_id, url=url, title=title[:400], published=c["start"],
                text=c["sentence"], extracted=True,
            )).inserted_primary_key[0]
            days = max(1, (c["end"] - c["start"]).days + 1)
            conn.execute(db.calls.insert().values(
                creator_id=src.creator_id, item_id=item_id, ticker=c["ticker"], direction="up",
                call_date=c["start"], horizon_days=max(30, days), quote=c["sentence"],
                source_url=src.url, status="pending", extracted_by="disclosure",
            ))
            added += 1
        conn.execute(db.creator_sources.update().where(db.creator_sources.c.id == src.id)
                     .values(last_checked=datetime.now(timezone.utc)))
    return added
