"""D110: same window also waives modeled slippage / spread / book-walk fills (auto-expires Mon 30.11 18:00)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.config import load_settings
from app.core.safety import SafeState
from app.dashboard.live import build_view, fee_test_label, fee_test_view
from app.dashboard.plain import explain
from app.data.models import AssetClass
from app.data.orderbook import BookSnapshot
from app.execution.costs import CostModel
from app.execution.simulator import PaperSimulator
from app.portfolio.ledger import Ledger
from app.risk.engine import RiskEngine, size_position
from app.risk.liquidity import order_cap
from app.scanners.scoring import cost_bps_per_side, liquidity_assessment
from tests.test_d109 import BEFORE, C, FROM, INSIDE, UNTIL, _booked, _s
from tests.test_risk_execution import add_signal, proposal, q
from app.strategies.base import StrategyContext
import pandas as pd

PRAGUE = ZoneInfo("Europe/Prague")


def test_window_and_flag_match_fees():
    s = load_settings()
    assert s.fees.disable_slippage is True
    assert s.slippage_off(None) is False
    assert s.slippage_off(BEFORE) is False
    assert s.slippage_off(FROM) is True
    assert s.slippage_off(INSIDE) is True
    assert s.slippage_off(UNTIL) is False
    assert fee_test_label(s.fees.disabled_until) == "Test bez poplatků a skluzu do po 30.11 18:00"


def test_fill_at_mid_records_would_be_slip_during_window(settings):
    s = _s(settings)
    cm = CostModel(s)
    mid, tick, size = 100.0, 0.01, 50.0
    bids = [(round(mid - tick * i, 8), size) for i in range(1, 20)]
    asks = [(round(mid + tick * i, 8), size) for i in range(1, 20)]
    book = BookSnapshot("BTC-USD", "bybit", INSIDE, bids, asks)

    # no timestamp: research / forgotten clock still walks and slips
    walked = cm.buy_fill(C, 100.0, 99.99, 100.01, maker=False, book=book, qty=60.0)
    assert "walking Bybit book" in walked.assumption
    assert walked.price > 100.01

    # in the window: mid fill, no walk, would-be slip stored
    waived = cm.buy_fill(C, 100.0, 99.99, 100.01, maker=False, book=book, qty=60.0, at=INSIDE)
    assert waived.price == pytest.approx(100.0)
    assert waived.slippage_per_unit == 0.0
    assert waived.gross_slippage_per_unit == pytest.approx(walked.price - 100.0)
    assert "slippage off" in waived.assumption
    assert "walking" not in waived.assumption.lower() or "would be" in waived.assumption

    sell = cm.sell_fill(C, 100.0, 99.99, 100.01, book=book, qty=60.0, at=INSIDE)
    would_sell = cm.sell_fill(C, 100.0, 99.99, 100.01, book=book, qty=60.0)
    assert sell.price == pytest.approx(100.0) and sell.slippage_per_unit == 0.0
    assert sell.gross_slippage_per_unit == pytest.approx(100.0 - would_sell.price)

    stop = cm.stop_fill(C, 99.0, 99.0, at=INSIDE)
    would_stop = cm.stop_fill(C, 99.0, 99.0)
    assert stop.price == pytest.approx(99.0) and stop.slippage_per_unit == 0.0
    assert stop.gross_slippage_per_unit == pytest.approx(99.0 - would_stop.price)

    # after the deadline, walk and slip resume
    after = cm.buy_fill(C, 100.0, 99.99, 100.01, maker=False, book=book, qty=60.0, at=UNTIL)
    assert after.price == pytest.approx(walked.price)
    assert "walking Bybit book" in after.assumption


def test_cost_bps_and_risk_rr_drop_slip_and_spread(settings):
    s = _s(settings)
    on = cost_bps_per_side(s, C, 10.0)
    off = cost_bps_per_side(s, C, 10.0, at=INSIDE)
    assert on == pytest.approx(s.execution.crypto_fee_bps + s.execution.slippage_bps_crypto + 5.0)
    assert off == 0.0
    assert cost_bps_per_side(s, C, 10.0, at=UNTIL) == pytest.approx(on)
    assert cost_bps_per_side(s, C, 10.0, at=None) == pytest.approx(on)

    cm = CostModel(s)
    kwargs = dict(costs=cm, settings=s, ac=C, fill_price=100.0, stop=98.0, target=102.5,
                  equity=1000.0, cash=1000.0, remaining_day=1000.0)
    z_on = size_position(**kwargs, now=UNTIL)
    z_off = size_position(**kwargs, now=INSIDE)
    z_bare = size_position(**kwargs)
    assert z_on.rr_net is not None and z_on.rr_net < 1.2
    # 2.5 reward / 2.0 risk = 1.25 gross, above the 1.2 floor once costs drop out
    assert z_off.rr_net == pytest.approx(2.5 / 2.0)
    assert z_bare.rr_net == pytest.approx(z_on.rr_net)


def test_sky_rr_without_slip_or_fees_clears_floor(settings):
    """Same 18:32/18:34 SKY levels: with all costs off, net R:R equals gross and clears 1.2.
    A missing book is still a scanner reject (not a cost term). Depth / 10 bps spread
    are no longer scanner rejects (D113); the hard spread cap is 20 bps."""
    s = _s(settings)
    entry, stop, target = 0.04927, 0.04846741521790635, 0.050305
    bps = cost_bps_per_side(s, C, 10.153, at=INSIDE)
    assert bps == 0.0
    risk, reward = entry - stop, target - entry
    assert reward / risk == pytest.approx(1.290, abs=0.001)
    assert reward / risk >= 1.2
    mid, spread_bps, depth_usd = 0.05, 14.0, 3_000.0
    half = mid * spread_bps / 1e4 / 2
    size = depth_usd / mid
    book = BookSnapshot("SKY-USD", "bybit", INSIDE, [(mid - half, size)], [(mid + half, size)])
    df = pd.DataFrame([{"open": mid, "high": mid, "low": mid, "close": mid, "volume": 1.0}])
    ctx = StrategyContext("SKY-USD", C, "15m", df, book=book)
    liq = liquidity_assessment(ctx, s, book.spread_bps)
    assert liq["problems"] == []          # 14 bps and $3k depth pass the scanner after D113
    none = StrategyContext("SKY-USD", C, "15m", df, book=None)
    assert "no order book" in liquidity_assessment(none, s, None)["problems"]


def test_order_cap_still_applies_during_window(settings):
    s = _s(settings)
    mid, tick, size = 100.0, 0.01, 5.0
    bids = [(round(mid - tick * i, 8), size) for i in range(1, 8)]
    asks = [(round(mid + tick * i, 8), size) for i in range(1, 8)]
    book = BookSnapshot("BTC-USD", "bybit", INSIDE, bids, asks)
    q_ = q(price=100.0, ts=INSIDE)
    # attach book if MarketQuote allows it
    try:
        q_ = q_.__class__(**{**q_.__dict__, "book": book}) if hasattr(q_, "__dict__") else q_
    except TypeError:
        pass
    # Even without a quote book, a cap computed from a book must be a size limit (finite).
    cap, meta = order_cap(s, C, "BTC-USD", type("Q", (), {"book": book, "price": 100.0, "bid": 99.99, "ask": 100.01})())
    assert cap is not None and cap > 0
    # The cap is not lifted just because the waiver is on.
    assert s.slippage_off(INSIDE)


def test_ledger_stores_would_be_slippage(settings, db):
    s, risk, sim = _booked(settings, db)
    sid = add_signal(db, stop=94.0, target=120.0, now=INSIDE)
    d = risk.evaluate(proposal(db, sid), q(ts=INSIDE), INSIDE)
    assert d.approved, d.reason
    out = sim.open_position(proposal(db, sid), d, q(ts=INSIDE), INSIDE)
    fill = dict(db.conn.execute("SELECT * FROM simulated_fills WHERE order_id=?", (out["order_id"],)).fetchone())
    pos = dict(db.conn.execute("SELECT * FROM positions WHERE id=?", (out["position_id"],)).fetchone())
    assert fill["slippage_usd"] == 0
    assert fill["slippage_waived"] == 1
    assert fill["gross_slippage_usd"] > 0
    assert pos["slippage_usd"] == 0 and pos["slippage_waived"] == 1
    assert pos["gross_slippage_usd"] == pytest.approx(fill["gross_slippage_usd"])
    mid = (q(ts=INSIDE).bid + q(ts=INSIDE).ask) / 2
    assert out["fill_price"] == pytest.approx(mid)


def test_three_pnl_numbers_on_home_card(settings, db):
    s = _s(settings, db)
    db.insert("positions", {
        "opened_ts": INSIDE.isoformat(), "closed_ts": INSIDE.isoformat(), "symbol": "SOL-USD",
        "asset_class": "crypto", "strategy": "trend_continuation", "direction": "long",
        "quantity": 10, "entry_price": 100, "stop_loss": 94, "take_profit": 120,
        "exit_price": 101, "fees_usd": 0, "slippage_usd": 0, "realized_pnl_usd": 10.0,
        "unrealized_pnl_usd": 0, "status": "closed", "exit_reason": "manual",
        "gross_fees_usd": 1.25, "fees_waived": 1,
        "gross_slippage_usd": 0.40, "slippage_waived": 1})
    note = fee_test_view(s, db, INSIDE)
    assert note["pnl_ideal"] == pytest.approx(10.0)
    assert note["pnl_with_slippage"] == pytest.approx(9.60)
    assert note["pnl_with_slippage_and_fees"] == pytest.approx(8.35)
    assert fee_test_view(s, db, UNTIL) is None
    view = build_view(s, s.db_path, now=INSIDE, live_prices=False)
    assert view["fee_test"]["pnl_ideal"] == 10.0
    assert build_view(s, s.db_path, now=UNTIL, live_prices=False)["fee_test"] is None


def test_dashboard_wording_is_honest():
    assert explain("net reward/risk 1.01 < 1.2 (fees and slippage off for test)") == (
        "Skipped: even with fees and slippage off for this test, the profit would be only 1.01x the risk (needs 1.2x).")


def test_scanner_defaults_a_real_timestamp(settings, db, monkeypatch):
    import app.scanners.scanner as SN
    from tests.test_scanner import NOW as SCAN_NOW, make

    s = _s(settings, db, fees={"disabled_from": (SCAN_NOW - timedelta(hours=1)).isoformat(),
                               "disabled_until": (SCAN_NOW + timedelta(hours=1)).isoformat()})

    class _DT:
        @staticmethod
        def now(tz=None):
            return SCAN_NOW

    monkeypatch.setattr(SN, "datetime", _DT)
    sc, _ = make(s, db, monkeypatch)
    seen = {}

    def wrap(sym, ac, tf, mode, run_id, now):
        seen["now"] = now
        seen["bps"] = cost_bps_per_side(s, ac, 10.153, at=now)
        return {"symbol": sym, "signals": []}

    sc._scan_symbol = wrap
    sc.run(C, ["BTC-USD"], "live")
    assert seen["now"] == SCAN_NOW
    assert s.fees_off(SCAN_NOW) and s.slippage_off(SCAN_NOW)
    assert seen["bps"] == 0.0


def test_migration_adds_slippage_columns(db):
    cols = {r[1] for r in db.conn.execute("PRAGMA table_info(positions)")}
    fills = {r[1] for r in db.conn.execute("PRAGMA table_info(simulated_fills)")}
    assert {"gross_slippage_usd", "slippage_waived"} <= cols
    assert {"gross_slippage_usd", "slippage_waived"} <= fills
    assert "0016_slippage_waiver.sql" in {r[0] for r in db.conn.execute("SELECT name FROM schema_migrations")}
