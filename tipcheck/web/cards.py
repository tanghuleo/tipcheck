"""Shareable verdict cards (PNG, 1200x630) for texts, group chats and social posts.

Messaging apps show a link's preview image, so the person who got a tip can paste the stock's
link back into the chat and everyone sees the verdict without opening anything.
"""
from __future__ import annotations

import io
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).parent / "static" / "fonts"
BLUE = (11, 92, 255)
INK = (21, 24, 29)
SUB = (93, 100, 112)
LINE = (227, 230, 234)
WHITE = (255, 255, 255)
LEVEL = {  # solid badge color, as on the site
    "pump": (212, 42, 31),
    "warn": (184, 92, 0),
    "clear": (18, 128, 74),
    "none": (93, 100, 112),
}
SHORT = {"pump": "Pump pattern", "warn": "Warning signs", "clear": "No pump pattern", "none": "No data"}
ZONES = ((0, 35, (18, 128, 74)), (35, 60, (232, 163, 61)), (60, 100, (212, 42, 31)))


@lru_cache(maxsize=16)
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def _logo(d: ImageDraw.ImageDraw, x: float, y: float, s: float, bg=BLUE, fg=WHITE) -> None:
    """Rounded blue square with a white speech bubble holding a check mark."""
    d.rounded_rectangle([x, y, x + s, y + s], radius=int(s * .22), fill=bg)
    k = s / 32
    d.rounded_rectangle([x + 7 * k, y + 8 * k, x + 25 * k, y + 22 * k], radius=int(3 * k), fill=fg)
    d.polygon([(x + 10 * k, y + 21.5 * k), (x + 15 * k, y + 21.5 * k), (x + 9.5 * k, y + 26 * k)], fill=fg)
    d.line([(x + 11.5 * k, y + 15 * k), (x + 14.5 * k, y + 18 * k), (x + 20.5 * k, y + 12 * k)],
           fill=bg, width=max(2, int(2.4 * k)), joint="curve")


def _wrap_fit(d, text: str, font_name: str, size: int, max_w: int, min_size: int = 16):
    f = _font(font_name, size)
    while d.textlength(text, font=f) > max_w and size > min_size:
        size -= 1
        f = _font(font_name, size)
    return f


def verdict_card(site: str, ticker: str, level: str, headline: str, score: int | None,
                 day: date | None, reasons: list[str], record: str) -> bytes:
    w, h = 1200, 630
    img = Image.new("RGB", (w, h), WHITE)
    d = ImageDraw.Draw(img)
    bold = "public-sans-latin-700-normal.woff"
    reg = "public-sans-latin-400-normal.woff"

    _logo(d, 56, 44, 52)
    d.text((124, 52), site, font=_font(bold, 34), fill=INK)
    if day:
        d.text((w - 56, 58), f"{day:%b %-d, %Y} close", font=_font(reg, 26), fill=SUB, anchor="ra")

    d.text((56, 140), ticker, font=_font(bold, 96), fill=INK)

    color = LEVEL.get(level, LEVEL["none"])
    top, bottom = 268, 456
    d.line([(56, top), (w - 56, top)], fill=LINE, width=2)
    d.line([(56, bottom), (w - 56, bottom)], fill=LINE, width=2)
    # solid score badge, then the verdict word and the 0-100 meter
    bx, by, bs = 56, top + 22, bottom - top - 44
    d.rounded_rectangle([bx, by, bx + bs, by + bs], radius=12, fill=color)
    d.text((bx + bs / 2, by + bs / 2), "–" if score is None else str(score),
           font=_font(bold, 64), fill=WHITE, anchor="mm")
    word = SHORT.get(level, headline)
    tx = bx + bs + 36
    d.text((tx, by + 6), word, font=_wrap_fit(d, word, bold, 54, w - 56 - tx), fill=INK)
    if score is not None:
        mx0, mx1, my = tx, w - 56, by + bs - 34
        span = mx1 - mx0
        for lo, hi, c in ZONES:
            d.rectangle([mx0 + span * lo / 100 + (3 if lo else 0), my, mx0 + span * hi / 100, my + 12], fill=c)
        px = mx0 + span * max(0, min(100, score)) / 100
        d.rounded_rectangle([px - 6, my - 12, px + 6, my + 24], radius=3, fill=INK, outline=WHITE, width=3)
        for lo, hi, _ in ZONES:
            name = {0: "Normal", 35: "Watch", 60: "Flagged"}[lo]
            d.text((mx0 + span * (lo + hi) / 200, my + 32), name, font=_font(reg, 22), fill=SUB, anchor="ma")

    line = reasons[0] if reasons else record
    d.text((56, 484), line, font=_wrap_fit(d, line, reg, 30, w - 112), fill=INK)
    d.text((56, h - 70), "A warning sign, not proof of fraud. Not investment advice.", font=_font(reg, 24), fill=SUB)

    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=3)
    return buf.getvalue()


def app_icon(size: int, maskable: bool = False) -> bytes:
    img = Image.new("RGB", (size, size), BLUE)
    d = ImageDraw.Draw(img)
    inner = size * (0.8 if maskable else 1.0)
    off = (size - inner) / 2
    _logo(d, off, off, inner)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def site_card(site: str) -> bytes:
    """The share picture for pages without a stock card of their own (home, track record...)."""
    w, h = 1200, 630
    img = Image.new("RGB", (w, h), WHITE)
    d = ImageDraw.Draw(img)
    bold = "public-sans-latin-700-normal.woff"
    reg = "public-sans-latin-400-normal.woff"
    _logo(d, 56, 44, 52)
    d.text((124, 52), site, font=_font(bold, 34), fill=INK)
    d.text((56, 190), "Got a stock tip?", font=_font(bold, 84), fill=INK)
    d.text((56, 300), "Check in seconds whether it trades like a pump-and-dump.",
           font=_wrap_fit(d, "Check in seconds whether it trades like a pump-and-dump.", reg, 40, w - 112), fill=INK)
    span, my = w - 112, 420
    for lo, hi, c in ZONES:
        d.rectangle([56 + span * lo / 100 + (3 if lo else 0), my, 56 + span * hi / 100, my + 14], fill=c)
    for lo, hi, _ in ZONES:
        name = {0: "Normal", 35: "Watch", 60: "Flagged"}[lo]
        d.text((56 + span * (lo + hi) / 200, my + 30), name, font=_font(reg, 26), fill=SUB, anchor="ma")
    d.text((56, h - 70), "Free. Every U.S. stock, scanned every weeknight. Not investment advice.",
           font=_font(reg, 24), fill=SUB)
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=3)
    return buf.getvalue()
