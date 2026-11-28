"""D107: crypto liquidity cap from Bybit linear-perp depth + 24h turnover.

A new crypto order may be at most the notional that walks the Bybit book with
estimated slippage <= the threshold (5 bps majors, 10 bps alts), and also at
most `max_order_pct_24h_turnover` of 24h turnover. Stocks (and crypto when the
Bybit book is unavailable) keep the D106 fallback: 1% of average bar dollar
volume. The cap only SHRINKS size (same leverage); it does not waive other rails.
"""
from __future__ import annotations

from typing import Any

from app.config import Settings
from app.data.models import AssetClass
from app.data.orderbook import BookSnapshot


def slip_limit_bps(settings: Settings, symbol: str) -> float:
    majors = {s.upper() for s in (settings.execution.liquidity_majors or [])}
    ex = settings.execution
    return ex.max_slippage_bps_majors if symbol.upper() in majors else ex.max_slippage_bps_alts


def crypto_cap(settings: Settings, symbol: str, book: BookSnapshot | None,
               turnover_24h: float | None, side: str = "buy") -> tuple[float | None, dict]:
    ex = settings.execution
    meta: dict = {"source": None, "book_cap": None, "turnover_cap": None,
                  "slip_bps": slip_limit_bps(settings, symbol), "turnover_24h": turnover_24h,
                  "turn_pct": ex.max_order_pct_24h_turnover, "pct_limit": ex.max_order_pct_bar_dollar_volume}
    caps: list[float] = []
    if book is not None and book.asks and book.bids:
        bcap = max(0.0, book.max_notional_within_slip(side, meta["slip_bps"]))
        meta["book_cap"] = bcap
        caps.append(bcap)
    if turnover_24h and turnover_24h > 0:
        tcap = turnover_24h * ex.max_order_pct_24h_turnover / 100
        meta["turnover_cap"] = tcap
        caps.append(tcap)
    if not caps:
        return None, meta
    cap = min(caps)
    if meta["book_cap"] is not None and meta["turnover_cap"] is not None:
        meta["source"] = "book+turnover"
    elif meta["book_cap"] is not None:
        meta["source"] = "book"
    else:
        meta["source"] = "turnover"
    return cap, meta


def order_cap(settings: Settings, ac: AssetClass, symbol: str,
              q: Any, side: str = "buy") -> tuple[float | None, dict]:
    """Cap used at sizing time. Crypto prefers Bybit book + turnover; otherwise bar volume."""
    if ac == AssetClass.CRYPTO:
        cap, meta = crypto_cap(settings, symbol, getattr(q, "book", None),
                               getattr(q, "turnover_24h", None), side)
        if cap is not None:
            return cap, meta
    else:
        meta = {"source": None, "book_cap": None, "turnover_cap": None, "slip_bps": None,
                "bar_cap": None, "avg_bar_dollar_volume": getattr(q, "avg_bar_dollar_volume", None),
                "pct_limit": settings.execution.max_order_pct_bar_dollar_volume,
                "turn_pct": settings.execution.max_order_pct_24h_turnover}
    adv = getattr(q, "avg_bar_dollar_volume", None)
    meta.setdefault("avg_bar_dollar_volume", adv)
    meta.setdefault("pct_limit", settings.execution.max_order_pct_bar_dollar_volume)
    if adv and adv > 0:
        cap = adv * settings.execution.max_order_pct_bar_dollar_volume / 100
        meta["source"] = "bar"
        meta["bar_cap"] = cap
        return cap, meta
    return None, meta


def cap_detail(meta: dict, note: str | None, uncapped: float | None, notional: float, leverage: float) -> str:
    src = meta.get("source") or "liquidity"
    if src == "bar":
        body = f"{meta.get('pct_limit', 1):g}% of average bar dollar volume"
    elif src == "book":
        body = f"Bybit book walk {meta.get('slip_bps', 0):g} bps"
    elif src == "turnover":
        body = f"{meta.get('turn_pct', 0.05):g}% of 24h turnover"
    else:
        body = f"Bybit book walk {meta.get('slip_bps', 0):g} bps / {meta.get('turn_pct', 0.05):g}% of 24h turnover"
    if note and uncapped is not None:
        return f"{note} (${uncapped:,.0f} → ${notional:,.0f}; {body}; {leverage:g}x leverage unchanged)"
    return body
