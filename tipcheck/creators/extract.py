"""Pull dated stock calls out of creator posts, episodes and video descriptions.

Every extracted claim goes into the review queue as "pending". Nothing is published until a
person approves it at /admin/review, because a misread joke or hypothetical published about
a named person is the project's biggest legal risk.

With ANTHROPIC_API_KEY set (or after `ant auth login`), Claude reads each item and returns
structured claims. Without credentials, a cautious pattern matcher finds explicit cashtags
($XYZ) next to bullish or bearish words; it misses a lot, and everything still gets reviewed.
"""
from __future__ import annotations

import json
import os
import re

from sqlalchemy import select
from sqlalchemy.engine import Connection

from .. import db
from ..config import settings

CLAIM_SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "U.S. ticker symbol, uppercase, no $"},
                    "direction": {"type": "string", "enum": ["up", "down"]},
                    "horizon_days": {"type": "integer", "description": "Time frame the speaker gave, in calendar days; 90 if none"},
                    "quote": {"type": "string", "description": "The speaker's exact words making the call, under 300 characters"},
                    "is_genuine_call": {"type": "boolean", "description": "False for jokes, hypotheticals, quotes of other people, or past trades mentioned in passing"},
                },
                "required": ["ticker", "direction", "horizon_days", "quote", "is_genuine_call"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["claims"],
    "additionalProperties": False,
}

SYSTEM = """You extract stock predictions from finance creators' posts, podcast transcripts and video descriptions.
A claim counts only when the creator themself says a specific stock will rise or fall, or tells the audience to buy or sell it.
Skip jokes, hypotheticals, quotes of other people, sponsor reads, and past trades mentioned without a view on what comes next.
Copy the creator's exact words for the quote. If there are no claims, return an empty list."""

BULL = re.compile(r"\b(buy|buying|load(ing)? up|moon|explode|rip|double|undervalued|going up|bullish|top pick|calls)\b", re.I)
BEAR = re.compile(r"\b(sell|short|puts|bearish|overvalued|going down|dump)\b", re.I)
CASHTAG = re.compile(r"\$([A-Z]{1,5})\b")
# "Sky Quarry (NASDAQ: SKYQ)". Investor relations media are paid by the companies they
# feature, so a feature counts as a call that the stock will rise.
EXCHANGE_TAG = re.compile(r"\((?:NASDAQ|NYSE(?: American)?|NYSE MKT|OTC(?:QB|QX| ?Markets| ?Pink)?|CSE|TSXV?|CBOE)"
                          r"\s*:\s*([A-Z]{1,5})\)", re.I)
FEATURE_PLATFORMS = {"Investor relations media"}


def feature_claims(text: str) -> list[dict]:
    claims, seen = [], set()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for t in EXCHANGE_TAG.findall(sentence):
            t = t.upper()
            if t not in seen:
                seen.add(t)
                claims.append({"ticker": t, "direction": "up", "horizon_days": 90,
                               "quote": sentence.strip()[:300], "is_genuine_call": True})
    return claims


def pattern_claims(text: str) -> list[dict]:
    claims = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        tags = CASHTAG.findall(sentence)
        if not tags:
            continue
        direction = "down" if BEAR.search(sentence) and not BULL.search(sentence) else "up" if BULL.search(sentence) else None
        if not direction:
            continue
        for t in dict.fromkeys(tags):
            claims.append({"ticker": t, "direction": direction, "horizon_days": 90,
                           "quote": sentence.strip()[:300], "is_genuine_call": True})
    return claims


def claude_claims(title: str, text: str) -> list[dict]:
    import anthropic

    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=settings.anthropic_model,
        max_tokens=16000,
        system=SYSTEM,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if a safety classifier declines, the API retries on a fallback model
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": CLAIM_SCHEMA}},
        messages=[{"role": "user", "content": f"Title: {title}\n\n{text}"}],
    )
    if response.stop_reason == "refusal":
        return []
    body = next((b.text for b in response.content if b.type == "text"), "")
    try:
        return json.loads(body).get("claims", [])
    except json.JSONDecodeError:
        return []


def _have_claude() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def extract_pending(conn: Connection, limit: int = 50) -> int:
    use_claude = _have_claude()
    # Communities are places, not people: their posts are kept but no calls are pulled out.
    communities = select(db.creators.c.id).where(db.creators.c.platform == "community")
    conn.execute(db.creator_items.update().where(
        db.creator_items.c.extracted.is_not(True) & db.creator_items.c.creator_id.in_(communities)
    ).values(extracted=True))
    items = conn.execute(select(db.creator_items).where(db.creator_items.c.extracted.is_not(True))
                         .order_by(db.creator_items.c.published.desc()).limit(limit)).all()
    added = 0
    for it in items:
        text = it.text or ""
        found = claude_claims(it.title or "", text) if use_claude else pattern_claims(f"{it.title}. {text}")
        for c in found:
            if not c.get("is_genuine_call", True):
                continue
            ticker = c["ticker"].upper().lstrip("$")
            if not re.fullmatch(r"[A-Z0-9.]{1,6}", ticker):
                continue
            conn.execute(db.calls.insert().values(
                creator_id=it.creator_id, item_id=it.id, ticker=ticker, direction=c["direction"],
                call_date=it.published, horizon_days=int(c.get("horizon_days") or 90),
                quote=c["quote"][:500], source_url=it.url, status="pending",
                extracted_by=settings.anthropic_model if use_claude else "pattern",
            ))
            added += 1
        conn.execute(db.creator_items.update().where(db.creator_items.c.id == it.id).values(extracted=True))
    return added


def extract_features(conn: Connection) -> int:
    """Queue every company an investor relations outlet featured, once per item and ticker.
    Runs over all of their items each night, so items collected before this rule existed count too."""
    rows = conn.execute(
        select(db.creator_items).join(db.creators, db.creators.c.id == db.creator_items.c.creator_id)
        .where(db.creators.c.platform.in_(FEATURE_PLATFORMS))).all()
    added = 0
    for it in rows:
        for c in feature_claims(f"{it.title}. {it.text or ''}"):
            exists = conn.execute(select(db.calls.c.id).where(
                (db.calls.c.item_id == it.id) & (db.calls.c.ticker == c["ticker"]))).first()
            if exists:
                continue
            conn.execute(db.calls.insert().values(
                creator_id=it.creator_id, item_id=it.id, ticker=c["ticker"], direction="up",
                call_date=it.published, horizon_days=90, quote=c["quote"][:500], source_url=it.url,
                status="pending", extracted_by="feature",
            ))
            added += 1
    return added
