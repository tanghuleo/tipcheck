"""What the public record and the website may show from the news check.

Yahoo Finance's terms limit republishing its headlines. The scan still reads them to decide
whether news explains a move, and the private database keeps them, but nothing public repeats
their text: the ledger keeps only the date, source and whether the item counted, and the site
says "a Yahoo Finance headline" instead of quoting it.

Headline text is shown only when it matches an item from a source that may be quoted, so a
headline whose source can't be told is left out too.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date

UNQUOTED_SOURCES = {"Yahoo Finance"}


def news_seen(seen: list[dict]) -> list[dict]:
    """The news-check list without headline text from sources that can't be quoted."""
    out = []
    for n in seen or []:
        n = dict(n)
        if n.get("source") in UNQUOTED_SOURCES:
            n.pop("title", None)
        out.append(n)
    return out


def _label(text: str, seen: list[dict]) -> str:
    """`text` if it's a quotable headline from `seen`, otherwise a description without it."""
    text = text or ""
    matches = [n for n in seen or [] if n.get("title") and text
               and (n["title"].startswith(text) or text.startswith(n["title"]))]
    if any(n.get("source") not in UNQUOTED_SOURCES for n in matches):
        return text  # also carried by a source that may be quoted, such as the company's own release
    n = matches[0] if matches else None
    if n and n.get("source") in UNQUOTED_SOURCES:
        try:
            when = date.fromisoformat(n.get("date", ""))
            return f"a {n['source']} headline from {when:%B} {when.day}"
        except ValueError:
            return f"a {n['source']} headline"
    return "a headline from the last 7 days"


def verdict(v):  # noqa: ANN001, ANN201
    """A copy of a Verdict that is safe to show on the site."""
    if v is None:
        return None
    seen = list(v.news_seen or [])
    signals = [replace(s, detail=_label(s.detail, seen)) if s.key == "catalyst" else s
               for s in v.signals]
    return replace(v, signals=signals, explaining_news=[_label(t, seen) for t in v.explaining_news],
                   news_seen=news_seen(seen))
