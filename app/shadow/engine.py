"""SHADOW FORWARD TEST (DECISIONS D91) - how strategies "learn" while paper trading.

Every live signal with valid long levels - from EVERY strategy, including ones that failed backtest
validation or are unavailable - opens a simulated trade on a separate, append-only shadow ledger
(`shadow_positions` -> `shadow_trades`) at the real current quote with the same cost model, stop and
target as the plan. It never touches the $1,000 portfolio, the risk engine, positions or Alpaca.

"Learning" = evidence-based promotion / demotion only (no parameter optimisation).
D115 unified live gate (tightens D91; the D96 paper_trade_unvalidated bypass no longer grants main entries):
  promote  shadow -> eligible (live) : >= shadow_min_trades closed shadow trades and, over the last
                                shadow_window trades, PF > shadow_promote_pf, expectancy R > 0 after
                                costs, max drawdown <= validation.max_drawdown_pct of starting equity
  demote   eligible -> shadow : rolling-window PF <= shadow_demote_pf OR expectancy R <= 0
Each decision is appended to `strategy_status_log`. An eligible ("live") strategy may trade in the main
paper ledger, still under every M5 risk limit (quant state `shadow_promoted`). Losers stay shadow-only
and are re-promoted automatically when the window recovers. Risk re-reads live_ok() at decision time.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.data.calendar import regular_close_at
from app.data.models import AssetClass
from app.execution.costs import CostModel


def _table_exists(db, name: str) -> bool:
    return db.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def window_stats(trades: list[dict]) -> dict:
    pnl = [t["pnl_usd"] for t in trades]
    rs = [t["r_multiple"] for t in trades]
    wins = [x for x in pnl if x > 0]
    losses = [x for x in pnl if x <= 0]
    gl = -sum(losses)
    pf = (sum(wins) / gl) if gl > 0 else (None if not wins else float("inf"))
    eq = peak = dd = 0.0
    for x in pnl:
        eq += x
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"n": len(trades), "win_rate": (len(wins) / len(pnl)) if pnl else None, "profit_factor": pf,
            "expectancy_r": (sum(rs) / len(rs)) if rs else None, "max_drawdown_usd": round(dd, 4),
            "net_pnl_usd": round(sum(pnl), 4)}


class ShadowEngine:
    def __init__(self, settings, db):
        self.s, self.db = settings, db
        self.v = settings.validation
        self.costs = CostModel(settings)

    @property
    def ready(self) -> bool:
        return self.v.shadow_enabled and _table_exists(self.db, "shadow_positions")

    def _risk_budget(self) -> float:
        return self.s.portfolio.starting_equity_usd * self.s.risk.max_risk_per_trade_pct / 100

    # ------------------------------------------------------------------ entries
    def open_from_signals(self, run_ids: list[int], quote_fn, now: datetime) -> list[dict]:
        if not self.ready or not run_ids:
            return []
        qm = ",".join("?" * len(run_ids))
        rows = self.db.conn.execute(
            f"SELECT * FROM signals WHERE scan_run_id IN ({qm}) AND direction='long' AND entry_price > 0 "
            f"AND stop_loss > 0 AND take_profit > entry_price AND stop_loss < entry_price", run_ids).fetchall()
        out = []
        for r in rows:
            if self.db.conn.execute("SELECT 1 FROM shadow_positions WHERE signal_id=? OR (strategy=? AND symbol=? "
                                    "AND status='open')", (r["id"], r["strategy"], r["symbol"])).fetchone():
                continue
            try:
                q = quote_fn(r["symbol"], now)
            except Exception:
                q = None
            if q is None or not q.price:
                continue
            ac = AssetClass(r["asset_class"])
            fill = self.costs.buy_fill(ac, q.price, q.bid, q.ask, at=now)
            if fill.price <= r["stop_loss"]:
                continue
            qty = self._risk_budget() / (fill.price - r["stop_loss"])
            fee, gross, waived = self.costs.fee_charge(qty * fill.price, ac, self.costs.maker_entry(ac), at=now)
            self.db.insert("shadow_positions", {
                "opened_ts": now.isoformat(), "signal_id": r["id"], "symbol": r["symbol"], "asset_class": ac.value,
                "strategy": r["strategy"], "timeframe": r["timeframe"], "validation_status": r["validation_status"],
                "entry_price": fill.price, "stop_loss": r["stop_loss"], "take_profit": r["take_profit"], "initial_stop": r["stop_loss"], "initial_target": r["take_profit"],
                "quantity": qty, "planned_risk_usd": self._risk_budget(), "entry_fee_usd": fee, "mark_price": fill.price,
                "gross_entry_fee_usd": gross, "fees_waived": int(waived)})
            out.append({"symbol": r["symbol"], "strategy": r["strategy"], "entry": fill.price})
        return out

    # ------------------------------------------------------------------ management
    def manage(self, bars_fn, now: datetime, bars15_fn=None) -> list[dict]:
        if not self.ready:
            return []
        out = []
        for pos in [dict(r) for r in self.db.conn.execute("SELECT * FROM shadow_positions WHERE status='open'")]:
            try:
                bars = bars_fn(pos)
                res = self._manage_one(pos, bars, now)
                if res is None and bars15_fn is not None and bars:       # D92: same management as the main ledger
                    from app.execution.management import TradeManager
                    cur = dict(self.db.conn.execute("SELECT * FROM shadow_positions WHERE id=?", (pos["id"],)).fetchone())
                    last = cur["mark_price"] or bars[-1].close
                    ac = AssetClass(cur["asset_class"])
                    adj = TradeManager(self.s, self.db).apply(
                        "shadow", cur, bars15_fn(cur["symbol"]), last, now,
                        lambda p, why: self._close(p, self.costs.sell_fill(ac, last, at=now).price, why, now),
                        partial_fn=lambda p, qty, level, ts: self._partial(p, qty, level, ts))
                    res = next((a for a in adj if a["kind"] == "exit"), None)
                if res:
                    out.append(res)
            except Exception as e:                      # shadow problems never affect the main ledger
                self.db.log_error("shadow.manage", e)
        self.evaluate(now)          # D115: re-read the live gate every cycle, not only after a close
        return out

    def _manage_one(self, pos: dict, bars, now: datetime) -> dict | None:
        ac = AssetClass(pos["asset_class"])
        opened = datetime.fromisoformat(pos["opened_ts"])
        after = datetime.fromisoformat(pos["last_managed_bar"]) if pos["last_managed_bar"] else None
        last_complete = None
        for b in sorted(bars or [], key=lambda x: x.open_time):
            if b.open_time < opened or (after is not None and b.open_time <= after):
                continue
            if b.low <= pos["stop_loss"]:
                return self._close(pos, self.costs.stop_fill(ac, pos["stop_loss"], b.open, at=now).price, "stop_loss", now)
            if b.high > pos["take_profit"]:
                return self._close(pos, self.costs.target_fill(ac, pos["take_profit"], b.open, at=now).price, "take_profit", now)
            if b.is_complete:
                last_complete = b.open_time
        last = bars[-1].close if bars else None
        reason = None
        if ac == AssetClass.STOCK:
            close, opened_close = regular_close_at(now), regular_close_at(opened)
            if close is None or (opened_close and now >= opened_close - timedelta(
                    minutes=self.s.risk.stock_flatten_minutes_before_close)):
                reason = "eod_flatten"
        elif now - opened >= timedelta(hours=self.s.risk.crypto_max_hold_hours):
            reason = "max_hold_time"
        if reason and last:
            return self._close(pos, self.costs.sell_fill(ac, last, at=now).price, reason, now)
        if last:
            self.db.conn.execute("UPDATE shadow_positions SET mark_price=?, last_managed_bar=COALESCE(?, last_managed_bar) "
                                 "WHERE id=? AND status='open'",
                                 (last, last_complete.isoformat() if last_complete else None, pos["id"]))
        return None

    def _partial(self, pos: dict, qty: float, level: float, now: datetime) -> dict:
        """D116: realize qty on the shadow ledger at the +1 R limit; remainder stays open."""
        ac = AssetClass(pos["asset_class"])
        qty = min(float(qty), float(pos["quantity"]))
        if qty <= 0 or qty >= float(pos["quantity"]):
            return {"status": "open", "skipped": "invalid partial qty"}
        fill = self.costs.target_fill(ac, level, level, at=now)
        px = fill.price
        exit_fee, exit_gross, exit_waived = self.costs.fee_charge(qty * px, ac, True, at=now)
        rem = float(pos["quantity"]) - qty
        entry_fees = float(pos["entry_fee_usd"] or 0)
        alloc = entry_fees * (qty / float(pos["quantity"])) if pos["quantity"] else 0.0
        pnl = (px - pos["entry_price"]) * qty - alloc - exit_fee
        keys = pos.keys() if hasattr(pos, "keys") else pos
        prior = float(pos["realized_partial_usd"] or 0) if "realized_partial_usd" in keys else 0.0
        prior_pq = float(pos["partial_qty"] or 0) if "partial_qty" in keys else 0.0
        orig_qty = float(pos["original_quantity"] or pos["quantity"]) if "original_quantity" in keys else float(pos["quantity"])
        orig_risk = pos["original_planned_risk_usd"] if "original_planned_risk_usd" in keys and pos["original_planned_risk_usd"] else pos["planned_risk_usd"]
        rem_risk = (orig_risk or 0) * (rem / orig_qty) if orig_qty else pos["planned_risk_usd"]
        ts = now.isoformat()
        with self.db.transaction():
            self.db.conn.execute(
                "UPDATE shadow_positions SET quantity=?, entry_fee_usd=?, realized_partial_usd=?, partial_qty=?, "
                "partial_ts=?, planned_risk_usd=?, original_quantity=COALESCE(original_quantity, ?), "
                "original_planned_risk_usd=COALESCE(original_planned_risk_usd, ?) "
                "WHERE id=? AND status='open' AND quantity>=?",
                (rem, round(entry_fees - alloc, 8), round(prior + pnl, 8), prior_pq + qty, ts, rem_risk,
                 orig_qty, orig_risk, pos["id"], qty))
        return {"position_id": pos["id"], "reason": "partial_tp", "exit_price": px, "qty": qty,
                "quantity": rem, "partial_qty": prior_pq + qty, "pnl": round(pnl, 6), "status": "open"}

    def _close(self, pos: dict, px: float, reason: str, now: datetime) -> dict:
        ac = AssetClass(pos["asset_class"])
        exit_fee, exit_gross, exit_waived = self.costs.fee_charge(
            pos["quantity"] * px, ac, reason == "take_profit" and self.costs.maker_entry(ac), at=now)
        fees = pos["entry_fee_usd"] + exit_fee
        keys = pos.keys() if hasattr(pos, "keys") else pos
        entry_gross = pos["gross_entry_fee_usd"] if "gross_entry_fee_usd" in keys and pos["gross_entry_fee_usd"] is not None else pos["entry_fee_usd"]
        gross_fees = entry_gross + exit_gross
        waived = int(pos["fees_waived"] or 0) if "fees_waived" in keys else 0
        waived = waived or int(exit_waived)
        rem_pnl = (px - pos["entry_price"]) * pos["quantity"] - fees
        already = float(pos["realized_partial_usd"] or 0) if "realized_partial_usd" in keys else 0.0
        pnl = rem_pnl + already
        risk = pos["original_planned_risk_usd"] if "original_planned_risk_usd" in keys and pos["original_planned_risk_usd"] else pos["planned_risk_usd"]
        r = pnl / risk if risk else 0.0
        ts = now.isoformat()
        with self.db.transaction():
            self.db.conn.execute("UPDATE shadow_positions SET status='closed', closed_ts=?, exit_price=?, exit_reason=?, "
                                 "pnl_usd=?, r_multiple=?, mark_price=?, fees_waived=? WHERE id=? AND status='open'",
                                 (ts, px, reason, round(pnl, 8), round(r, 6), px, waived, pos["id"]))
            self.db.insert("shadow_trades", {
                "ts": ts, "shadow_position_id": pos["id"], "signal_id": pos["signal_id"], "symbol": pos["symbol"],
                "asset_class": ac.value, "strategy": pos["strategy"], "opened_ts": pos["opened_ts"], "closed_ts": ts,
                "entry_price": pos["entry_price"], "exit_price": px, "quantity": pos["quantity"],
                "planned_risk_usd": pos["planned_risk_usd"], "fees_usd": round(fees, 8), "pnl_usd": round(pnl, 8),
                "r_multiple": round(r, 6), "exit_reason": reason,
                "gross_fees_usd": round(gross_fees, 8), "fees_waived": waived})
        return {"symbol": pos["symbol"], "strategy": pos["strategy"], "reason": reason, "pnl": round(pnl, 4), "r": round(r, 3)}

    # ------------------------------------------------------------------ promotion / demotion
    def trades(self, strategy: str, ac: str) -> list[dict]:
        return [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM shadow_trades WHERE strategy=? AND asset_class=? ORDER BY closed_ts, id", (strategy, ac))]

    def status(self, strategy: str, ac: str) -> str:
        if not _table_exists(self.db, "strategy_status_log"):
            return "shadow"
        r = self.db.conn.execute("SELECT to_status FROM strategy_status_log WHERE strategy=? AND asset_class=? "
                                 "ORDER BY id DESC LIMIT 1", (strategy, ac)).fetchone()
        return r["to_status"] if r else "shadow"

    def live_ok(self, strategy: str, ac: str) -> bool:
        """True when the rolling shadow window currently passes the D115 live gate (may trade on main)."""
        if not _table_exists(self.db, "shadow_trades"):
            return False
        _, proposed, _, _ = self.decide(strategy, ac)
        return proposed == "eligible"

    def decide(self, strategy: str, ac: str) -> tuple[str, str, dict, dict]:
        """(current, proposed, all-time stats, window stats) - pure function of the shadow ledger."""
        allt = self.trades(strategy, ac)
        win = allt[-self.v.shadow_window:]
        ws, st = window_stats(win), window_stats(allt)
        cur = self.status(strategy, ac)
        dd_limit = self.s.portfolio.starting_equity_usd * self.v.max_drawdown_pct / 100
        pf = ws["profit_factor"]
        pf_ok = pf is not None and (pf == float("inf") or pf > self.v.shadow_promote_pf)
        exp_ok = (ws["expectancy_r"] or 0) > 0
        if cur == "shadow":
            ok = (len(allt) >= self.v.shadow_min_trades and pf_ok and exp_ok
                  and ws["max_drawdown_usd"] <= dd_limit)
            return cur, ("eligible" if ok else "shadow"), st, ws
        # already live: drop off the main ledger when the rolling window is no longer positive
        bad = (len(win) >= self.v.shadow_min_trades and (
            (pf is not None and pf != float("inf") and pf <= self.v.shadow_demote_pf)
            or (ws["expectancy_r"] or 0) <= 0))
        return cur, ("shadow" if bad else "eligible"), st, ws

    def evaluate(self, now: datetime | None = None) -> list[dict]:
        if not self.ready:
            return []
        now = now or datetime.now(timezone.utc)
        changes = []
        for r in self.db.conn.execute("SELECT DISTINCT strategy, asset_class FROM shadow_trades").fetchall():
            cur, new, st, ws = self.decide(r["strategy"], r["asset_class"])
            if new == cur:
                continue
            pf = ws["profit_factor"]
            reason = (f"{'PROMOTED' if new == 'eligible' else 'DEMOTED'}: last {ws['n']} shadow trades PF "
                      f"{'inf' if pf == float('inf') else round(pf or 0, 3)}, expectancy {round(ws['expectancy_r'] or 0, 3)} R, "
                      f"max DD ${ws['max_drawdown_usd']:.2f} ({st['n']} total)")
            self.db.insert("strategy_status_log", {
                "ts": now.isoformat(), "strategy": r["strategy"], "asset_class": r["asset_class"], "from_status": cur,
                "to_status": new, "n_trades": st["n"], "window_n": ws["n"],
                "profit_factor": None if pf in (None, float("inf")) else round(pf, 4),
                "expectancy_r": ws["expectancy_r"], "max_drawdown_usd": ws["max_drawdown_usd"], "reason": reason})
            self.db.log_event("strategy_" + ("promoted" if new == "eligible" else "demoted"), "shadow",
                              f"{r['asset_class']}/{r['strategy']}: {reason}", "warning")
            changes.append({"strategy": r["strategy"], "asset_class": r["asset_class"], "to": new, "reason": reason})
        return changes

    def summary(self, strategies: dict[str, list[str]]) -> list[dict]:
        rows = []
        ready = _table_exists(self.db, "shadow_trades")
        for ac, names in strategies.items():
            for name in names:
                cur, _, st, ws = self.decide(name, ac) if ready else ("shadow", None, window_stats([]), window_stats([]))
                open_n = self.db.conn.execute("SELECT COUNT(*) FROM shadow_positions WHERE status='open' AND strategy=? "
                                              "AND asset_class=?", (name, ac)).fetchone()[0] if ready else 0
                rows.append({"asset": ac, "strategy": name, "status": cur, "n": st["n"], "target": self.v.shadow_min_trades,
                             "open": open_n, "window_pf": ws["profit_factor"], "window_n": ws["n"],
                             "win_rate": ws["win_rate"], "expectancy_r": ws["expectancy_r"],
                             "max_drawdown_usd": ws["max_drawdown_usd"], "net_pnl_usd": st["net_pnl_usd"]})
        return rows


def strategy_names() -> dict[str, list[str]]:
    from app.strategies.crypto import CRYPTO_STRATEGIES
    from app.strategies.stock import STOCK_STRATEGIES
    return {"crypto": list(CRYPTO_STRATEGIES), "stock": list(STOCK_STRATEGIES)}
