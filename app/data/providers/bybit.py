"""Public (keyless) Bybit v5 market data for USDT linear perps.

Used only for liquidity (order book + 24h turnover) at decision time. Not a
quote-consensus source: perp/spot basis must not mix into the price check.
Trading endpoints are never called (and are on the live-URL block list).
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.data.models import AssetClass, Quote
from app.data.orderbook import BookSnapshot, _levels, validate_book
from app.data.providers.base import BaseProvider, DataFormatError, ProviderError, SymbolNotSupported


class BybitPublic(BaseProvider):
    name = "bybit"
    asset_class = AssetClass.CRYPTO
    BASE = "https://api.bybit.com"
    min_interval_s = 0.1

    def map_symbol(self, symbol: str) -> str:
        base = symbol.split("-")[0].upper()
        return f"{base}USDT"

    def fetch_candles(self, symbol, timeframe, limit=100, now=None):
        raise SymbolNotSupported("bybit is liquidity-only")

    def fetch_quote(self, symbol) -> Quote:
        raise SymbolNotSupported("bybit is liquidity-only")

    def _result(self, j: dict, what: str) -> dict:
        if not isinstance(j, dict):
            raise DataFormatError(f"bybit: non-object {what}")
        if j.get("retCode") not in (0, "0", None):
            raise ProviderError(f"bybit: {what} retCode={j.get('retCode')} {j.get('retMsg', '')}"[:200])
        r = j.get("result")
        if not isinstance(r, dict):
            raise DataFormatError(f"bybit: missing result for {what}")
        return r

    def fetch_book(self, symbol: str, depth: int = 200) -> BookSnapshot:
        limit = min(max(int(depth), 1), 500)
        r = self._result(self._get_json(f"{self.BASE}/v5/market/orderbook",
                                        {"category": "linear", "symbol": self.map_symbol(symbol), "limit": limit}),
                         "orderbook")
        ts = (datetime.fromtimestamp(int(r["ts"]) / 1000, timezone.utc)
              if r.get("ts") else datetime.now(timezone.utc))
        b = BookSnapshot(symbol, self.name, ts, _levels(r.get("b") or [], "bybit"),
                         _levels(r.get("a") or [], "bybit"))
        validate_book(b)
        return b

    def fetch_turnover_24h(self, symbol: str) -> float:
        r = self._result(self._get_json(f"{self.BASE}/v5/market/tickers",
                                        {"category": "linear", "symbol": self.map_symbol(symbol)}),
                         "ticker")
        rows = r.get("list") or []
        if not rows:
            raise SymbolNotSupported(f"bybit: no ticker for {symbol}")
        return float(rows[0]["turnover24h"])
