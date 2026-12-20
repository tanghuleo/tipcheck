"""Server-rendered SVG charts: no JavaScript, fast on phones, readable by search engines."""
from __future__ import annotations

from datetime import date
from html import escape

INK = "#15181d"
MUTED = "#5d6470"
RULE = "#e3e6ea"
DOWN = "#d42a1f"
UP = "#12804a"
VOL = "#c9ced6"
LINE = "#0b5cff"


def _fmt_price(p: float) -> str:
    return f"${p:,.2f}" if p >= 1 else f"${p:.3f}"


def price_volume(bars: list, flags: list[date], width: int = 720, height: int = 300,
                 title: str = "") -> str:
    """Closing price line over daily volume bars, with a marker on each flagged day."""
    if len(bars) < 2:
        return ""
    pad_l, pad_r, pad_t = 8, 64, 14
    price_h = int(height * 0.66)
    vol_top = price_h + 22
    vol_h = height - vol_top - 22
    n = len(bars)
    step = (width - pad_l - pad_r) / (n - 1)
    lo = min(b.low for b in bars)
    hi = max(b.high for b in bars)
    span = (hi - lo) or hi or 1
    vmax = max(b.volume for b in bars) or 1

    def x(i: int) -> float:
        return pad_l + i * step

    def y(p: float) -> float:
        return pad_t + (hi - p) / span * (price_h - pad_t)

    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}" '
             f'xmlns="http://www.w3.org/2000/svg" class="chart">']
    if title:
        parts.append(f"<title>{escape(title)}</title>")
    # price gridlines: high, mid, low
    for p in (hi, (hi + lo) / 2, lo):
        parts.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{y(p):.1f}" y2="{y(p):.1f}" stroke="{RULE}" stroke-width="1"/>')
        parts.append(f'<text x="{width - pad_r + 6}" y="{y(p) + 4:.1f}" font-size="12" fill="{MUTED}" class="mono">{_fmt_price(p)}</text>')
    flag_set = set(flags)
    # volume bars
    bw = max(1.0, step * 0.7)
    for i, b in enumerate(bars):
        h = b.volume / vmax * vol_h
        color = DOWN if b.date in flag_set else VOL
        parts.append(f'<rect x="{x(i) - bw / 2:.1f}" y="{vol_top + vol_h - h:.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{color}"/>')
    parts.append(f'<text x="{width - pad_r + 6}" y="{vol_top + 10}" font-size="12" fill="{MUTED}">Volume</text>')
    # price line
    pts = " ".join(f"{x(i):.1f},{y(b.close):.1f}" for i, b in enumerate(bars))
    parts.append(f'<polyline points="{pts}" fill="none" stroke="{LINE}" stroke-width="2" stroke-linejoin="round"/>')
    # flag markers
    for i, b in enumerate(bars):
        if b.date in flag_set:
            cx, cy = x(i), y(b.close)
            parts.append(f'<line x1="{cx:.1f}" x2="{cx:.1f}" y1="{pad_t}" y2="{vol_top + vol_h}" stroke="{DOWN}" stroke-width="1" stroke-dasharray="3 3"/>')
            parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5" fill="#fff" stroke="{DOWN}" stroke-width="2.5"/>')
    # date labels: first, last
    first, last = bars[0].date, bars[-1].date
    parts.append(f'<text x="{pad_l}" y="{height - 4}" font-size="12" fill="{MUTED}">{first:%b %-d, %Y}</text>')
    parts.append(f'<text x="{width - pad_r}" y="{height - 4}" font-size="12" fill="{MUTED}" text-anchor="end">{last:%b %-d, %Y}</text>')
    parts.append("</svg>")
    return "".join(parts)


def mini(bars: list, flags: list[date], width: int = 120, height: int = 30) -> str:
    """A tiny closing-price line for a table row, with flagged days dotted in red."""
    if len(bars) < 2:
        return ""
    lo = min(b.close for b in bars)
    hi = max(b.close for b in bars)
    span = (hi - lo) or hi or 1
    step = (width - 6) / (len(bars) - 1)
    flag_set = set(flags)

    def y(p: float) -> float:
        return 3 + (hi - p) / span * (height - 6)
    pts = " ".join(f"{3 + i * step:.1f},{y(b.close):.1f}" for i, b in enumerate(bars))
    dots = "".join(f'<circle cx="{3 + i * step:.1f}" cy="{y(b.close):.1f}" r="2.2" fill="{DOWN}"/>'
                   for i, b in enumerate(bars) if b.date in flag_set)
    return (f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" class="mini" aria-hidden="true" '
            f'xmlns="http://www.w3.org/2000/svg"><polyline points="{pts}" fill="none" stroke="{LINE}" '
            f'stroke-width="1.4" stroke-linejoin="round"/>{dots}</svg>')


def spark(bars: list, flags: list[date], width: int = 440, height: int = 96) -> str:
    """A small price line with its volume underneath, for the example verdict on the home page."""
    if len(bars) < 2:
        return ""
    pad = 6
    price_h = height * 0.68
    lo = min(b.close for b in bars)
    hi = max(b.close for b in bars)
    span = (hi - lo) or hi or 1
    vmax = max(b.volume for b in bars) or 1
    step = (width - 2 * pad) / (len(bars) - 1)
    flag_set = set(flags)

    def x(i: int) -> float:
        return pad + i * step

    def y(p: float) -> float:
        return pad + (hi - p) / span * (price_h - pad)

    parts = [f'<svg viewBox="0 0 {width} {height}" class="spark" xmlns="http://www.w3.org/2000/svg" '
             f'role="img" aria-label="Price and volume, last {len(bars)} trading days">']
    bw = max(1.0, step * 0.65)
    for i, b in enumerate(bars):
        h = (b.volume / vmax) ** 0.5 * (height - price_h - 4)  # square root keeps quiet days visible
        color = DOWN if b.date in flag_set else VOL
        parts.append(f'<rect x="{x(i) - bw / 2:.1f}" y="{height - h:.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{color}"/>')
    pts = " ".join(f"{x(i):.1f},{y(b.close):.1f}" for i, b in enumerate(bars))
    parts.append(f'<polyline points="{pts}" fill="none" stroke="{INK}" stroke-width="2" stroke-linejoin="round"/>')
    for i, b in enumerate(bars):
        if b.date in flag_set:
            parts.append(f'<circle cx="{x(i):.1f}" cy="{y(b.close):.1f}" r="4" fill="#fff" stroke="{DOWN}" stroke-width="2.2"/>')
    parts.append("</svg>")
    return "".join(parts)


def band_bars(bands: list[dict], width: int = 720) -> str:
    """Median return by score band, as bars about zero. Bands with no data are left empty."""
    rows = [b for b in bands]
    row_h, label_w, pad_r = 40, 150, 70
    height = row_h * len(rows) + 34
    vals = [b["median_ret"] for b in rows if b["median_ret"] is not None]
    if not vals:
        return ""
    vmin, vmax = min(min(vals) * 1.3, 0), max(max(vals) * 1.3, 0)
    span = (vmax - vmin) or 1
    plot_w = width - label_w - pad_r

    def x(v: float) -> float:
        return label_w + (v - vmin) / span * plot_w

    parts = [f'<svg viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" class="chart" '
             f'role="img" aria-label="Median return after the flag, by detector score">']
    zero = x(0)
    for i, b in enumerate(rows):
        top = 10 + i * row_h
        parts.append(f'<text x="0" y="{top + 22}" font-size="14" fill="{INK}">Score {b["label"]}</text>')
        parts.append(f'<text x="0" y="{top + 36}" font-size="12" fill="{MUTED}">{b["n"]} {"stock" if b["n"] == 1 else "stocks"}</text>')
        v = b["median_ret"]
        if v is None:
            continue
        x0, x1 = sorted((zero, x(v)))
        color = DOWN if v < 0 else UP
        parts.append(f'<rect x="{x0:.1f}" y="{top + 8}" width="{max(1, x1 - x0):.1f}" height="20" fill="{color}"/>')
        tx = x1 + 6 if v >= 0 else x0 - 6
        anchor = "start" if v >= 0 else "end"
        parts.append(f'<text x="{tx:.1f}" y="{top + 23}" font-size="13" fill="{INK}" text-anchor="{anchor}" class="mono">{v:+.0%}</text>')
    parts.append(f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="4" y2="{height - 24}" stroke="{INK}" stroke-width="1"/>')
    parts.append(f'<text x="{zero:.1f}" y="{height - 6}" font-size="12" fill="{MUTED}" text-anchor="middle">0%</text>')
    parts.append("</svg>")
    return "".join(parts)
