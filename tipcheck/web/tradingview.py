"""Which TradingView chart to show for a stock.

The site shows TradingView's free embedded chart instead of drawing its own, because the data
plan behind the scan doesn't allow showing its prices to the public. A bare ticker isn't enough:
TradingView resolves "SRL" to an Australian company, not Scully Royalty on the NYSE. So a chart
is shown only when the stock's exchange is known, and never guessed.
"""
from __future__ import annotations

import re

# Exchange codes (ISO 10383) to TradingView prefixes. TradingView lists NYSE American and
# NYSE Arca under AMEX, and Cboe BZX under CBOE.
PREFIX = {"XNAS": "NASDAQ", "XNYS": "NYSE", "XASE": "AMEX", "ARCX": "AMEX", "BATS": "CBOE"}
_PREFERRED = re.compile(r"^([A-Z]+)p([A-Z]?)$")  # LFTpA -> LFT/PA
_PLAIN = re.compile(r"^[A-Z]{1,6}(?:\.[A-Z])?$")


def symbol(ticker: str, exchange: str | None, otc: bool = False) -> str | None:
    """"NASDAQ:VRAX" for ("VRAX", "XNAS"), or None if the right chart isn't certain."""
    prefix = "OTC" if otc else PREFIX.get(exchange or "")
    if not prefix:
        return None
    m = _PREFERRED.match(ticker)
    if m:
        return f"{prefix}:{m[1]}/P{m[2]}"
    return f"{prefix}:{ticker}" if _PLAIN.match(ticker) else None
