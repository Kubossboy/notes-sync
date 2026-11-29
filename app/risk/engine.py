"""DETERMINISTIC RISK ENGINE (spec section 6).

Pure rules on numbers - no language model, no discretion. Every evaluation writes
one `risk_evaluations` row plus one `risk_checks` row per rule. Any exception
inside the engine = risk engine failure -> SAFE STATE + rejection (fail closed).
The AI/strategy layer can only *propose*; it cannot override a rejection.
"""
from __future__ import annotations

import json
import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.core.logging_setup import get_logger
from app.core.safety import SafeState
from app.data.calendar import regular_close_at, session_at
from app.data.models import AssetClass
from app.database.db import Database
from app.execution.costs import CostModel
from app.portfolio.ledger import Ledger, PortfolioState

log = get_logger("risk")


@dataclass
class Sizing:
    qty: float
    notional: float
    planned_risk: float
    budget: float
    fees: float
    rr_net: float | None
    per_unit_loss: float
    per_unit_gain: float
    capped_to: float | None = None          # D106 liquidity cap, if it shrank the size
    uncapped_notional: float | None = None
    gross_fees: float = 0.0                 # D109: would-be fees even when waived
    fees_waived: bool = False


def size_position(costs: CostModel, settings: Settings, ac: AssetClass, fill_price: float, stop: float,
                  target: float, equity: float, cash: float, remaining_day: float, leverage: float = 1.0,
                  risk_pct: float | None = None, max_notional: float | None = None,
                  now: datetime | None = None) -> Sizing:
    """Pure sizing function shared by the live risk engine and the backtester.
    Loss at the stop includes entry fee, stop slippage and exit fee; gain at target includes both fees.
    D106: `max_notional` (liquidity cap) may only SHRINK the size; leverage is unchanged.
    D109/D110: when fees and/or slippage are waived at `now`, those cost terms drop out of R:R and sizing."""
    r, ex = settings.risk, settings.execution
    mk = costs.maker_entry(ac)                       # D101: maker entry + maker TP, taker stop
    waived = costs.fees_disabled(now)
    slip_off = costs.slippage_off(now)
    fee_b = costs.fee_bps(ac, at=now) / 1e4
    fee_m = costs.fee_bps(ac, maker=mk, at=now) / 1e4
    stop_exit = stop if slip_off else stop * (1 - costs.slip(ac))
    tgt_exit = target if slip_off else (target * (1 - costs.maker_slip()) if mk else target)
    per_unit_loss = (fill_price - stop_exit) + fill_price * fee_m + stop_exit * fee_b
    per_unit_gain = (tgt_exit - fill_price) - fill_price * fee_m - tgt_exit * fee_m
    budget = equity * (r.max_risk_per_trade_pct if risk_pct is None else risk_pct) / 100
    comm = 2 * costs.commission(at=now)
    eff_budget = max(0.0, min(budget, remaining_day) - comm)
    qty_risk = eff_budget / per_unit_loss if per_unit_loss > 0 else 0.0
    qty_pos = equity * r.max_position_pct_equity / 100 * leverage / fill_price      # margin <= 50 % of equity
    qty_cash = max(0.0, cash - comm) / (fill_price * (1 / leverage + (2 * fee_b if leverage > 1 else fee_b)))
    caps = [qty_risk, qty_pos, qty_cash]
    qty_liq = (max_notional / fill_price) if max_notional and max_notional > 0 and fill_price > 0 else None
    if qty_liq is not None:
        caps.append(qty_liq)
    raw = min(caps) if caps else 0.0
    qty = costs.round_qty(max(0.0, raw), ac)          # floor to lot step: never rounds up through the cap
    notional = qty * fill_price
    planned = qty * per_unit_loss + comm
    gross = costs.gross_fee(notional, ac, mk) + costs.gross_fee(qty * target, ac, mk)
    fees = 0.0 if waived else gross
    rr = (qty * per_unit_gain - comm) / planned if planned > 0 else None
    uncapped = min(qty_risk, qty_pos, qty_cash)
    capped = qty_liq is not None and uncapped > qty_liq + 1e-12
    return Sizing(qty, notional, planned, budget, fees, rr, per_unit_loss, per_unit_gain,
                  capped_to=max_notional if capped else None,
                  uncapped_notional=uncapped * fill_price if capped else None,
                  gross_fees=gross, fees_waived=waived)


@dataclass
class Proposal:
    signal_id: int | None
    symbol: str
    asset_class: AssetClass
    strategy: str
    direction: str
    entry: float | None
    stop: float | None
    target: float | None
    score: float | None
    status: str
    expires_ts: datetime | None
    data_status: str | None
    validation_status: str | None = None     # validated | forward_test | shadow_promoted | failed | unavailable
    leverage: float = 1.0                    # D94: > 1 only for leveraged main-ledger entries
    risk_mult: float = 1.0                   # D104: learning scorecard may only SHRINK the risk budget (<= 1)

    @classmethod
    def from_signal_row(cls, r) -> "Proposal":
        vs = r["validation_status"] if "validation_status" in r.keys() else None
        return cls(r["id"], r["symbol"], AssetClass(r["asset_class"]), r["strategy"], r["direction"],
                   r["entry_price"], r["stop_loss"], r["take_profit"], r["total_score"], r["status"],
                   datetime.fromisoformat(r["expires_ts"]) if r["expires_ts"] else None, r["data_status"], vs)


@dataclass
class MarketQuote:
    price: float
    bid: float | None
    ask: float | None
    ts: datetime | None
    verdict: str                      # cross-check verdict
    avg_bar_dollar_volume: float | None = None
    book: object | None = None        # D107: Bybit BookSnapshot at decision time (crypto)
    turnover_24h: float | None = None


@dataclass
class Check:
    name: str
    passed: bool
    value: float | None = None
    limit: float | None = None
    detail: str = ""


@dataclass
class RiskDecision:
    evaluation_id: str
    approved: bool
    quantity: float = 0.0
    notional: float = 0.0
    planned_risk_usd: float = 0.0
    risk_budget_usd: float = 0.0
    expected_fill: float | None = None
    est_fees_usd: float = 0.0
    rr_net: float | None = None
    checks: list[Check] = field(default_factory=list)
    reason: str | None = None
    note: str | None = None                 # D106: plain-English size note when approved (never a loosened rail)
    fees_waived: bool = False               # D109
    est_gross_fees_usd: float = 0.0

    @property
    def failed(self) -> list[Check]:
        return [c for c in self.checks if not c.passed]


# Soft filters the OWNER may waive for an explicit manual trade (trade-manual). Hard limits - risk per
# trade, daily stop, max positions, no leverage, stop/target validity, net R:R >= 2, safe state, paper mode,
# quote quality, sessions - are never waivable.
MANUAL_WAIVABLE = frozenset({"strategy_validated_or_forward_test", "score_threshold"})


class RiskEngine:
    def __init__(self, settings: Settings, db: Database, safe: SafeState, ledger: Ledger | None = None):
        self.s, self.db, self.safe = settings, db, safe
        self.r, self.ex = settings.risk, settings.execution
        self.ledger = ledger or Ledger(settings, db)
        self.costs = CostModel(settings)

    # ------------------------------------------------------------------ public
    def evaluate(self, p: Proposal, q: MarketQuote | None, now: datetime | None = None,
                 marks: dict[str, float] | None = None, waive: frozenset = frozenset()) -> RiskDecision:
        now = now or datetime.now(timezone.utc)
        eid = uuid.uuid4().hex[:16]
        bad = set(waive) - MANUAL_WAIVABLE
        if bad:
            raise ValueError(f"not waivable (hard limits): {sorted(bad)}")
        try:
            st = self.ledger.state(now, marks)
            d = self._evaluate(eid, p, q, now, st, frozenset(waive))
        except Exception as e:                     # risk engine failure -> fail closed
            self.db.log_error("risk", e)
            self.safe.halt(f"risk engine failure: {type(e).__name__}: {e}", module="risk")
            d = RiskDecision(eid, False, checks=[Check("risk_engine_ok", False, detail=str(e))],
                             reason=f"risk engine failure: {e}")
            st = None
        self._journal(d, p, now, st)
        return d

    # ------------------------------------------------------------------ rules
    def _evaluate(self, eid: str, p: Proposal, q: MarketQuote | None, now: datetime,
                  st: PortfolioState, waive: frozenset = frozenset()) -> RiskDecision:
        C: list[Check] = []

        def add(name, ok, value=None, limit=None, detail=""):
            if not ok and name in waive and name in MANUAL_WAIVABLE:
                C.append(Check(name, True, value, limit, f"WAIVED by owner (manual trade): {detail}"))
            else:
                C.append(Check(name, bool(ok), value, limit, detail))
        ac = p.asset_class

        add("safe_state_normal", self.safe.trading_allowed(), detail=self.safe.status().reason or "")
        add("execution_mode_paper", self.ex.mode == "paper", detail=self.ex.mode)
        add("long_only", p.direction == "long" or self.ex.allow_short, detail=p.direction)
        add("signal_complete", p.status == "new",
            detail=f"signal status '{p.status}' (only complete, non-rejected signals are executable)")
        ft_ok = (p.validation_status == "forward_test"
                 and p.strategy in self.s.validation.forward_test_strategies)
        promoted = False
        if p.validation_status in ("shadow_promoted", "failed", "unavailable", "forward_test") or not ft_ok:
            # D115: re-check the live shadow gate at risk time (not the status log alone).
            # paper_trade_unvalidated no longer bypasses this. Configured forward-test
            # strategies (news_momentum, D93) still pass via ft_ok.
            try:
                from app.shadow.engine import ShadowEngine
                promoted = ShadowEngine(self.s, self.db).live_ok(p.strategy, ac.value)
            except Exception:
                promoted = False
        add("strategy_validated_or_forward_test", p.validation_status == "validated" or ft_ok or promoted,
            detail=f"validation status '{p.validation_status}' (failed / unvalidated strategies trade on main "
                   "only with a live shadow record: last 20 trades PF > 1.1 and avg R > 0; "
                   "forward_test only for configured non-backtestable strategies, internal ledger only)")
        min_score = self.s.validation.forward_test_min_score if ft_ok else self.s.scoring.min_score_to_trade
        add("score_threshold", (p.score or 0) >= min_score, p.score, min_score)
        add("signal_not_expired", p.expires_ts is None or now < p.expires_ts,
            detail=f"expires {p.expires_ts.isoformat() if p.expires_ts else '-'}")
        add("data_live", p.data_status == "live", detail=f"signal data {p.data_status}")

        # stop / target validity (spec: detect missing or invalid stop-loss)
        valid_levels = all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0
                           for x in (p.entry, p.stop, p.target))
        add("stop_loss_present_valid", valid_levels and p.stop < p.entry,
            p.stop, p.entry, "stop must exist, be > 0 and below entry (long)")
        add("take_profit_present_valid", valid_levels and p.target > p.entry, p.target, p.entry,
            "target must exist and be above entry (long)")

        # market quote quality ("if data is unreliable, trading must stop")
        q_ok = q is not None and q.price > 0 and q.verdict in ("agree", "single_source", "outlier_excluded")
        add("quote_reliable", q_ok, detail=f"verdict {q.verdict if q else 'none'}")
        if q is not None and q.ts is not None:
            age = (now - q.ts).total_seconds()
            add("quote_fresh", age <= self.ex.max_quote_age_seconds, round(age, 1), self.ex.max_quote_age_seconds)

        # session rules (stocks: regular session only, no entries just before the close)
        if ac == AssetClass.STOCK:
            sess = session_at(now)
            add("stock_regular_session", sess == "regular", detail=sess)
            close = regular_close_at(now)
            if close is not None and sess == "regular":
                mins = (close - now).total_seconds() / 60
                sw = self.s.swing
                if p.strategy == sw.strategy and sw.enabled:      # D103: overnight swing enters NEAR the close only
                    add("swing_entry_window", sw.last_minutes_before_close < mins <= sw.entry_minutes_before_close,
                        round(mins, 1), sw.entry_minutes_before_close, "minutes to close (15:45-15:59 New York)")
                    add("swing_unlevered", p.leverage == 1.0, p.leverage, 1.0, "overnight positions are never leveraged")
                else:
                    add("stock_entry_window", mins > self.r.stock_no_new_entries_minutes_before_close, round(mins, 1),
                        self.r.stock_no_new_entries_minutes_before_close, "minutes to close")

        # portfolio rules
        add("max_open_positions", len(st.open_positions) < self.r.max_open_positions,
            len(st.open_positions), self.r.max_open_positions)
        add("no_existing_position_in_symbol", all(x["symbol"] != p.symbol for x in st.open_positions),
            detail="no pyramiding / averaging down")
        dup = self.db.conn.execute("SELECT id FROM order_requests WHERE signal_id=? AND purpose='entry'",
                                   (p.signal_id,)).fetchone() if p.signal_id is not None else None
        add("no_duplicate_order_for_signal", dup is None, detail=f"existing order {dup[0]}" if dup else "")
        from app.risk import leverage as LV
        L = p.leverage
        daily_limit = st.day_start_equity * (LV.daily_pct(self.s) if L > 1 else self.r.max_daily_loss_pct) / 100
        if L > 1:
            floor = self.s.portfolio.starting_equity_usd * (1 - self.r.lev_max_drawdown_pct / 100)
            add("leveraged_drawdown_floor", st.equity > floor, round(st.equity, 4), round(floor, 4))
        add("daily_loss_limit_not_reached", st.daily_loss < daily_limit, round(st.daily_loss, 4),
            round(daily_limit, 4), f"day {st.trading_day}")
        add("consecutive_losses_today", st.consecutive_losses_today < self.r.max_consecutive_losses_per_day,
            st.consecutive_losses_today, self.r.max_consecutive_losses_per_day, "anti revenge trading")
        last_loss = self.ledger.last_loss_ts(p.symbol)
        if last_loss is not None and self.r.symbol_cooldown_minutes_after_loss > 0:
            since = (now - last_loss).total_seconds() / 60
            add("symbol_cooldown_after_loss", since >= self.r.symbol_cooldown_minutes_after_loss,
                round(since, 1), self.r.symbol_cooldown_minutes_after_loss, "minutes since last loss in symbol")

        d = RiskDecision(eid, False, checks=C)
        # ---- sizing (only meaningful with valid levels and a quote)
        if valid_levels and q_ok and p.stop < p.entry < p.target:
            fill = self.costs.buy_fill(ac, q.price, q.bid, q.ask, at=now)
            add("price_not_below_stop", fill.price > p.stop, fill.price, p.stop)
            r_unit = p.entry - p.stop
            drift = (fill.price - p.entry) / r_unit
            add("no_chasing_entry_drift", drift <= self.r.max_entry_drift_r, round(drift, 3),
                self.r.max_entry_drift_r, "R units between signal entry and expected fill")
            fee_b = self.costs.fee_bps(ac, at=now) / 1e4
            daily_rem = max(0.0, daily_limit - st.daily_loss)
            rp = LV.risk_pct(self.s) if L > 1 else self.r.max_risk_per_trade_pct
            from app.risk.liquidity import cap_detail, order_cap
            cap, liq_meta = order_cap(self.s, ac, p.symbol, q)    # D107 book+turnover; D106 shrink; leverage unchanged
            z = size_position(self.costs, self.s, ac, fill.price, p.stop, p.target, st.equity, st.cash, daily_rem,
                              L, rp * max(0.0, min(1.0, p.risk_mult)), max_notional=cap, now=now)
            qty, notional, planned, budget, fees, rr = z.qty, z.notional, z.planned_risk, z.budget, z.fees, z.rr_net
            remaining_day, comm = daily_rem, 2 * self.costs.commission(at=now)
            add("position_size_positive", qty > 0, qty, None, "after rounding to lot step")
            add("min_notional", notional >= self.ex.min_notional_usd, round(notional, 4), self.ex.min_notional_usd)
            add("risk_within_limit", planned <= budget + 1e-9, round(planned, 4), round(budget, 4),
                f"{self.r.max_risk_per_trade_pct}% of current equity {st.equity:.2f}")
            add("risk_within_remaining_daily_budget", planned <= remaining_day + 1e-9, round(planned, 4),
                round(remaining_day, 4))
            if L > 1:
                liq = LV.liq_price(fill.price, L, self.ex.maintenance_margin_pct)
                stop_px = p.stop if self.costs.slippage_off(now) else p.stop * (1 - self.costs.slip(ac))
                add("stop_before_liquidation", stop_px > liq, p.stop, round(liq, 6),
                    f"isolated {L:g}x, mmr {self.ex.maintenance_margin_pct}%")
                add("cash_covers_margin_and_fees", notional / L + fees + comm <= st.cash + 1e-9,
                    round(notional / L + fees, 4), round(st.cash, 4), "max loss = margin + fees -> equity never < 0")
            else:
                add("no_leverage_cash_covers_notional", notional * (1 + fee_b) + comm <= st.cash + 1e-9,
                    round(notional, 4), round(st.cash, 4))
            min_rr = self.r.lev_min_reward_risk if L > 1 else (self.s.validation.forward_test_min_reward_risk
                      if p.validation_status == "forward_test" and p.strategy in self.s.validation.forward_test_strategies
                      else self.r.min_reward_risk)
            until = self.s.fees.disabled_until
            slip_off = self.costs.slippage_off(now)
            if z.fees_waived and slip_off and until is not None:
                from zoneinfo import ZoneInfo
                local = until.astimezone(ZoneInfo("Europe/Prague"))
                rr_detail = f"fees and slippage off for test until {local.day}.{local.month} {local.strftime('%H:%M')}"
            elif z.fees_waived and until is not None:
                from zoneinfo import ZoneInfo
                local = until.astimezone(ZoneInfo("Europe/Prague"))
                rr_detail = f"spread and slippage (fees off until {local.day}.{local.month} {local.strftime('%H:%M')})"
            elif slip_off:
                rr_detail = "slippage off for test"
            else:
                rr_detail = "after fees, spread and slippage"
            add("net_reward_risk", rr is not None and rr >= min_rr,
                None if rr is None else round(rr, 3), min_rr, rr_detail)
            note = None
            if cap is not None:
                if z.capped_to is not None:
                    note = "Size reduced to fit market liquidity"
                add("order_vs_liquidity", notional <= cap + 1e-6, round(notional, 4), round(cap, 4),
                    cap_detail(liq_meta, note, z.uncapped_notional, notional, L))
            if (not self.costs.maker_entry(ac)) and getattr(q, "book", None) is not None and qty > 0:
                walked = self.costs.buy_fill(ac, q.price, q.bid, q.ask, book=q.book, qty=qty, at=now)
                if walked.price > 0:
                    fill = walked
            d = RiskDecision(eid, False, qty, round(notional, 6), round(planned, 6), round(budget, 6),
                             fill.price, round(fees, 6), None if rr is None else round(rr, 3), C, note=note,
                             fees_waived=z.fees_waived, est_gross_fees_usd=round(z.gross_fees, 6))
        else:
            add("sizing_possible", False, detail="invalid levels or no reliable quote")
        d.checks = C
        d.approved = all(c.passed for c in C)
        d.reason = None if d.approved else "; ".join(f"{c.name}" + (f" ({c.detail})" if c.detail else "")
                                                       for c in C if not c.passed)
        if d.note and d.approved:
            self.db.log_event("size_reduced_liquidity", "risk",
                              f"{p.symbol}: {d.note} (${d.notional:,.0f} notional, {p.leverage:g}x).", "info")
        return d

    # ------------------------------------------------------------------ journal
    def _journal(self, d: RiskDecision, p: Proposal, now: datetime, st: PortfolioState | None) -> None:
        ts = now.isoformat()
        with self.db.transaction():
            self.db.insert("risk_evaluations", {
                "evaluation_id": d.evaluation_id, "ts": ts, "signal_id": p.signal_id, "symbol": p.symbol,
                "approved": int(d.approved), "quantity": d.quantity, "notional_usd": d.notional,
                "planned_risk_usd": d.planned_risk_usd, "risk_budget_usd": d.risk_budget_usd,
                "expected_fill": d.expected_fill, "est_fees_usd": d.est_fees_usd, "rr_net": d.rr_net,
                "equity_usd": st.equity if st else None, "cash_usd": st.cash if st else None,
                "day_start_equity_usd": st.day_start_equity if st else None,
                "daily_loss_usd": st.daily_loss if st else None, "reason": d.reason,
                "details_json": json.dumps({"proposal": {k: (v.isoformat() if isinstance(v, datetime) else
                                                             getattr(v, "value", v)) for k, v in asdict(p).items()},
                                            "note": d.note, "downsized": bool(d.note),
                                            "fees_waived": bool(getattr(d, "fees_waived", False)),
                                            "est_gross_fees_usd": getattr(d, "est_gross_fees_usd", None)})})
            for c in d.checks:
                self.db.insert("risk_checks", {
                    "ts": ts, "signal_id": p.signal_id, "check_name": c.name, "passed": int(c.passed),
                    "value": c.value, "limit_value": c.limit, "detail": c.detail or None,
                    "evaluation_id": d.evaluation_id})
