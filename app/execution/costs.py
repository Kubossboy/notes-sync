"""Deterministic fill / cost model shared by the risk engine and the paper simulator.

Assumptions (also written into every simulated fill):
* market buy  fills at ask (or last × (1 + assumed half spread)) × (1 + slippage)
* market sell fills at bid (or last × (1 − assumed half spread)) × (1 − slippage)
* stop-loss (stop-market) triggers when a bar trades at/below the stop; fills at
  min(stop, bar open) × (1 − slippage)  -> gaps through the stop are filled at the open
* take-profit (limit) fills only when a bar trades ABOVE the target, at max(target, bar open), no slippage
* stop and target touched in the same bar -> the stop is assumed first (conservative)
* fees = notional × fee bps (+ fixed commission per order)
* D101 crypto: entries are post-only limit buys at the bid (maker fee, ~1 bp slippage) and take-profits are
  limit sells (maker); stop-loss / time / manual exits are market (taker fee, taker slippage)
"""
from __future__ import annotations

import math
from datetime import datetime
from dataclasses import dataclass

from app.config import Settings
from app.data.models import AssetClass


@dataclass(frozen=True)
class Fill:
    """D110: `gross_slippage_per_unit` is the would-be cost vs mid/ideal even when slippage is waived."""
    price: float
    reference: float
    slippage_per_unit: float
    assumption: str
    gross_slippage_per_unit: float = 0.0


class CostModel:
    def __init__(self, settings: Settings):
        self.s = settings
        self.ex = settings.execution

    def maker_entry(self, ac: AssetClass) -> bool:
        return ac == AssetClass.CRYPTO and getattr(self.ex, "crypto_entry_order", "market") == "limit"

    def fees_disabled(self, at: datetime | None = None) -> bool:
        return self.s.fees_off(at)

    def raw_fee_bps(self, ac: AssetClass, maker: bool = False) -> float:
        """Configured fee bps, ignoring any temporary waiver."""
        if ac == AssetClass.CRYPTO:
            return self.ex.crypto_maker_fee_bps if maker else self.ex.crypto_fee_bps
        return self.ex.stock_fee_bps

    def fee_bps(self, ac: AssetClass, maker: bool = False, *, at: datetime | None = None) -> float:
        return 0.0 if self.fees_disabled(at) else self.raw_fee_bps(ac, maker)

    def commission(self, *, at: datetime | None = None) -> float:
        return 0.0 if self.fees_disabled(at) else self.ex.commission_per_trade_usd

    def maker_slip(self) -> float:
        return self.ex.slippage_bps_crypto_maker / 1e4

    def slip(self, ac: AssetClass) -> float:
        return (self.ex.slippage_bps_crypto if ac == AssetClass.CRYPTO else self.ex.slippage_bps_stock) / 1e4

    def half_spread(self, ac: AssetClass) -> float:
        return (self.ex.assumed_half_spread_bps_crypto if ac == AssetClass.CRYPTO
                else self.ex.assumed_half_spread_bps_stock) / 1e4

    def gross_fee(self, notional: float, ac: AssetClass, maker: bool = False) -> float:
        """Would-be fee (configured bps + commission), ignoring any temporary waiver."""
        return round(notional * self.raw_fee_bps(ac, maker) / 1e4 + self.ex.commission_per_trade_usd, 8)

    def fee(self, notional: float, ac: AssetClass, maker: bool = False, *, at: datetime | None = None) -> float:
        return 0.0 if self.fees_disabled(at) else self.gross_fee(notional, ac, maker)

    def fee_charge(self, notional: float, ac: AssetClass, maker: bool = False,
                   *, at: datetime | None = None) -> tuple[float, float, bool]:
        """Return (charged_fee, would-be fee, waived?). Slippage is not included."""
        gross = self.gross_fee(notional, ac, maker)
        waived = self.fees_disabled(at)
        return (0.0 if waived else gross, gross, waived)

    def quote_mid(self, last: float, bid: float | None = None, ask: float | None = None) -> float:
        """Best mid when both sides exist; otherwise last."""
        if bid and ask and bid > 0 and ask >= bid:
            return (bid + ask) / 2.0
        return last

    def slippage_off(self, at: datetime | None = None) -> bool:
        return self.s.slippage_off(at)

    def buy_fill(self, ac: AssetClass, last: float, bid: float | None = None, ask: float | None = None,
                 maker: bool | None = None, book=None, qty: float | None = None,
                 *, at: datetime | None = None) -> Fill:
        would = self._gross_buy_fill(ac, last, bid, ask, maker, book, qty)
        mid = self.quote_mid(last, bid, ask)
        gross = would.price - mid
        if not self.slippage_off(at):
            return Fill(would.price, would.reference, would.slippage_per_unit, would.assumption, gross)
        return Fill(mid, mid, 0.0,
                    f"test fill at mid/quote (slippage off; would be {would.price:.8g}, {would.assumption})",
                    gross)

    def _gross_buy_fill(self, ac: AssetClass, last: float, bid: float | None = None, ask: float | None = None,
                        maker: bool | None = None, book=None, qty: float | None = None) -> Fill:
        if self.maker_entry(ac) if maker is None else maker:
            if bid and ask and ask >= bid > 0:
                ref, how = bid, "bid"
            else:
                ref, how = last * (1 - self.half_spread(ac)), "last-half-spread"
            px = ref * (1 + self.maker_slip())
            return Fill(px, ref, px - ref, f"post-only limit buy at {how} + {self.maker_slip() * 1e4:.1f}bps (maker)")
        walked = self._walk(book, "buy", qty)
        if walked:
            return walked
        if ask and bid and ask >= bid > 0:
            ref, how = ask, "ask"
        else:
            ref, how = last * (1 + self.half_spread(ac)), f"last+{self.half_spread(ac) * 1e4:.1f}bps assumed half-spread"
        px = ref * (1 + self.slip(ac))
        return Fill(px, ref, px - ref, f"market buy at {how} + {self.slip(ac) * 1e4:.1f}bps slippage")

    def sell_fill(self, ac: AssetClass, last: float, bid: float | None = None, ask: float | None = None,
                  book=None, qty: float | None = None, *, at: datetime | None = None) -> Fill:
        would = self._gross_sell_fill(ac, last, bid, ask, book, qty)
        mid = self.quote_mid(last, bid, ask)
        gross = mid - would.price
        if not self.slippage_off(at):
            return Fill(would.price, would.reference, would.slippage_per_unit, would.assumption, gross)
        return Fill(mid, mid, 0.0,
                    f"test fill at mid/quote (slippage off; would be {would.price:.8g}, {would.assumption})",
                    gross)

    def _gross_sell_fill(self, ac: AssetClass, last: float, bid: float | None = None, ask: float | None = None,
                         book=None, qty: float | None = None) -> Fill:
        walked = self._walk(book, "sell", qty)
        if walked:
            return walked
        if ask and bid and ask >= bid > 0:
            ref, how = bid, "bid"
        else:
            ref, how = last * (1 - self.half_spread(ac)), f"last-{self.half_spread(ac) * 1e4:.1f}bps assumed half-spread"
        px = ref * (1 - self.slip(ac))
        return Fill(px, ref, ref - px, f"market sell at {how} - {self.slip(ac) * 1e4:.1f}bps slippage")

    def stop_fill(self, ac: AssetClass, stop: float, bar_open: float, book=None, qty: float | None = None,
                  *, at: datetime | None = None) -> Fill:
        would = self._gross_stop_fill(ac, stop, bar_open, book, qty)
        trigger = min(stop, bar_open)
        gross = trigger - would.price
        if not self.slippage_off(at):
            return Fill(would.price, would.reference, would.slippage_per_unit, would.assumption, gross)
        why = ("test stop at trigger (slippage off; gapped through stop)"
               if bar_open < stop else "test stop at trigger (slippage off)")
        return Fill(trigger, trigger, 0.0, f"{why}; would be {would.price:.8g}", gross)

    def _gross_stop_fill(self, ac: AssetClass, stop: float, bar_open: float, book=None,
                         qty: float | None = None) -> Fill:
        ref = min(stop, bar_open)
        gap = " (gapped through stop: filled from bar open)" if bar_open < stop else ""
        # Use the book's impact *at this qty* as extra slippage below the trigger (the book
        # at scan time is not the book at the stop, so we do not use its absolute VWAP).
        slip = self.slip(ac)
        if book is not None and qty and qty > 0:
            imp = book.impact_bps("sell", qty)
            if imp is not None:
                # impact vs mid includes the half-spread; for a stop the trigger is already
                # a price, so charge only the walk-past-the-touch component (vs best bid).
                vwap, filled, _ = book.walk("sell", qty=qty)
                if filled >= qty * 0.999 and book.best_bid > 0:
                    touch = (book.best_bid - vwap) / book.best_bid
                    slip = max(slip, max(0.0, touch))
        px = ref * (1 - slip)
        return Fill(px, stop, stop - px, f"stop-market at {ref:.6g} - {slip * 1e4:.1f}bps slippage{gap}")

    def _walk(self, book, side: str, qty: float | None) -> Fill | None:
        if book is None or not qty or qty <= 0:
            return None
        vwap, filled, _ = book.walk(side, qty=qty)
        if filled < qty * 0.999 or vwap <= 0:
            return None
        mid = book.mid
        bps = ((vwap - mid) if side == "buy" else (mid - vwap)) / mid * 1e4 if mid else 0.0
        if side == "buy":
            ref = book.best_ask
            return Fill(vwap, ref, vwap - ref, f"market buy walking Bybit book, {bps:.1f}bps vs mid")
        ref = book.best_bid
        return Fill(vwap, ref, ref - vwap, f"market sell walking Bybit book, {bps:.1f}bps vs mid")

    def target_fill(self, ac: AssetClass, target: float, bar_open: float, *, at: datetime | None = None) -> Fill:
        would = self._gross_target_fill(ac, target, bar_open)
        ideal = max(target, bar_open)
        gross = ideal - would.price
        if not self.slippage_off(at):
            return Fill(would.price, would.reference, would.slippage_per_unit, would.assumption, gross)
        return Fill(ideal, ideal, 0.0,
                    f"test take-profit at limit (slippage off; would be {would.price:.8g})", gross)

    def _gross_target_fill(self, ac: AssetClass, target: float, bar_open: float) -> Fill:
        px = max(target, bar_open)
        if self.maker_entry(ac):
            px2 = px * (1 - self.maker_slip())
            return Fill(px2, target, px - px2, f"take-profit limit (maker) - {self.maker_slip() * 1e4:.1f}bps")
        return Fill(px, target, 0.0, "take-profit limit (bar traded above target), no slippage")

    def round_qty(self, qty: float, ac: AssetClass) -> float:
        if ac == AssetClass.STOCK and not self.ex.fractional_stocks:
            return float(math.floor(qty + 1e-12))
        step = self.ex.crypto_qty_step if ac == AssetClass.CRYPTO else self.ex.stock_qty_step
        return round(math.floor(qty / step + 1e-9) * step, 10)
