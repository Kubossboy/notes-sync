"""D109: time-bounded paper fee waiver (auto-expires Sun 29.11 18:00 Europe/Prague)."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.config import load_settings
from app.core.safety import SafeState
from app.dashboard.live import build_view, fee_test_label, fee_test_view
from app.data.models import AssetClass
from app.data.orderbook import BookSnapshot
from app.execution.costs import CostModel
from app.execution.simulator import PaperSimulator
from app.portfolio.ledger import Ledger
from app.risk.engine import MarketQuote, RiskEngine, size_position
from app.scanners.scoring import cost_bps_per_side
from tests.test_risk_execution import add_signal, proposal, q

PRAGUE = ZoneInfo("Europe/Prague")
FROM = datetime(2026, 11, 28, 17, 0, tzinfo=PRAGUE)
UNTIL = datetime(2026, 11, 29, 18, 0, tzinfo=PRAGUE)
INSIDE = datetime(2026, 11, 29, 12, 0, tzinfo=PRAGUE)
BEFORE = datetime(2026, 11, 28, 16, 0, tzinfo=PRAGUE)
C = AssetClass.CRYPTO


def _s(settings, db=None, **over):
    exe = {"paper_leverage": 1, "crypto_entry_order": "market"}
    if "execution" in over:
        exe.update(over.pop("execution"))
    return load_settings(overrides={"paths": {"database": str(db.path if db is not None else settings.paths.database),
                                              "log_dir": settings.paths.log_dir},
                                    "app": {"environment": "test"},
                                    "execution": exe,
                                    "validation": {"paper_trade_unvalidated": True},
                                    "llm": {"enabled": False}, **over})


def test_default_yaml_window_and_label():
    s = load_settings()
    assert s.fees.disabled_from == FROM
    assert s.fees.disabled_until == UNTIL
    assert fee_test_label(s.fees.disabled_until) == "Test bez poplatků do ne 29.11 18:00"
    assert s.fees_off(None) is False
    assert s.fees_off(BEFORE) is False
    assert s.fees_off(FROM) is True
    assert s.fees_off(INSIDE) is True
    assert s.fees_off(UNTIL - timedelta(seconds=1)) is True
    assert s.fees_off(UNTIL) is False          # fees back on at 18:00 sharp
    assert s.fees_off(UNTIL + timedelta(minutes=1)) is False


def test_fee_zero_inside_window_gross_preserved_and_resumes(settings):
    s = _s(settings)
    cm = CostModel(s)
    gross = cm.gross_fee(1000, C)
    assert gross == pytest.approx(0.55)
    assert cm.fee(1000, C) == pytest.approx(0.55)          # no timestamp: still charged
    assert cm.fee(1000, C, at=BEFORE) == pytest.approx(0.55)
    assert cm.fee(1000, C, at=INSIDE) == 0.0
    assert cm.fee_bps(C, at=INSIDE) == 0.0
    assert cm.commission(at=INSIDE) == 0.0
    charged, would, waived = cm.fee_charge(1000, C, at=INSIDE)
    assert waived and charged == 0.0 and would == pytest.approx(gross)
    assert cm.fee(1000, C, at=UNTIL) == pytest.approx(0.55)
    assert cm.fee_bps(C, at=UNTIL) == pytest.approx(5.5)


def test_slippage_and_book_walk_stay_on_during_window(settings):
    s = _s(settings)
    cm = CostModel(s)
    mid, tick, size = 100.0, 0.01, 50.0
    bids = [(round(mid - tick * i, 8), size) for i in range(1, 20)]
    asks = [(round(mid + tick * i, 8), size) for i in range(1, 20)]
    book = BookSnapshot("BTC-USD", "bybit", INSIDE, bids, asks)
    walked = cm.buy_fill(C, 100.0, 99.99, 100.01, maker=False, book=book, qty=60.0)
    assert "walking Bybit book" in walked.assumption
    assert walked.price > 100.01                           # VWAP past the first ask, not a fee
    market = cm.buy_fill(C, 100.0, 99.99, 100.01, maker=False)
    assert market.price == pytest.approx(100.01 * (1 + s.execution.slippage_bps_crypto / 1e4))
    assert cm.slip(C) == pytest.approx(s.execution.slippage_bps_crypto / 1e4)


def test_scanner_cost_bps_drops_fee_keeps_slippage(settings):
    s = _s(settings)
    on = cost_bps_per_side(s, C)
    off = cost_bps_per_side(s, C, at=INSIDE)
    assert on == pytest.approx(s.execution.crypto_fee_bps + s.execution.slippage_bps_crypto)
    assert off == pytest.approx(s.execution.slippage_bps_crypto)
    assert off < on
    assert cost_bps_per_side(s, C, at=UNTIL) == pytest.approx(on)


def test_rr_filter_lets_more_trades_through_without_fees_then_resumes(settings):
    """Tight 2.5-point target: net R:R is below 1.2 with fees, above 1.2 once fees drop out."""
    s = load_settings(overrides={"paths": {"database": settings.paths.database},
                                 "execution": {"paper_leverage": 1, "crypto_entry_order": "market"},
                                 "risk": {"min_reward_risk": 1.2}})
    cm = CostModel(s)
    kwargs = dict(costs=cm, settings=s, ac=C, fill_price=100.0, stop=98.0, target=102.5,
                  equity=1000.0, cash=1000.0, remaining_day=1000.0)
    z_on = size_position(**kwargs, now=UNTIL)
    z_off = size_position(**kwargs, now=INSIDE)
    z_bare = size_position(**kwargs)
    assert z_on.rr_net is not None and z_on.rr_net < 1.2
    assert z_off.rr_net is not None and z_off.rr_net >= 1.2
    assert z_off.fees_waived and z_off.fees == 0 and z_off.gross_fees > 0
    assert z_bare.rr_net == pytest.approx(z_on.rr_net)
    assert not z_on.fees_waived and z_on.fees == pytest.approx(z_on.gross_fees)


def _booked(settings, db, **over):
    s = _s(settings, db, **over)
    safe = SafeState(db)
    led = Ledger(s, db)
    return s, RiskEngine(s, db, safe, led), PaperSimulator(s, db, safe, led)


def test_fill_records_would_be_fee_and_tags_waiver(settings, db):
    s, risk, sim = _booked(settings, db)
    sid = add_signal(db, stop=94.0, target=120.0, now=INSIDE)
    d = risk.evaluate(proposal(db, sid), q(ts=INSIDE), INSIDE)
    assert d.approved, d.reason
    assert d.fees_waived and d.est_fees_usd == 0 and d.est_gross_fees_usd > 0
    out = sim.open_position(proposal(db, sid), d, q(ts=INSIDE), INSIDE)
    assert out["fee"] == 0.0
    fill = dict(db.conn.execute("SELECT * FROM simulated_fills WHERE order_id=?", (out["order_id"],)).fetchone())
    assert fill["fee_usd"] == 0 and fill["fees_waived"] == 1 and fill["gross_fee_usd"] > 0
    assert "waived" in fill["assumptions"]
    pos = dict(db.conn.execute("SELECT * FROM positions WHERE id=?", (out["position_id"],)).fetchone())
    assert pos["fees_usd"] == 0 and pos["fees_waived"] == 1 and pos["gross_fees_usd"] == pytest.approx(fill["gross_fee_usd"])
    from app.execution.costs import Fill
    px = pos["entry_price"] + 1.0
    closed = sim.close_position(pos, Fill(px, px, 0.0, "test exit"), "manual", INSIDE)
    done = dict(db.conn.execute("SELECT * FROM positions WHERE id=?", (out["position_id"],)).fetchone())
    price_diff = (px - pos["entry_price"]) * pos["quantity"]
    assert done["fees_usd"] == 0 and done["fees_waived"] == 1
    assert done["realized_pnl_usd"] == pytest.approx(price_diff)
    assert done["gross_fees_usd"] > 0
    assert done["realized_pnl_usd"] - done["gross_fees_usd"] == pytest.approx(price_diff - done["gross_fees_usd"])
    assert closed["pnl"] == pytest.approx(price_diff)


def test_exit_after_deadline_charges_exit_fee_keeps_entry_waiver(settings, db):
    s, risk, sim = _booked(settings, db)
    sid = add_signal(db, stop=94.0, target=120.0, now=INSIDE)
    d = risk.evaluate(proposal(db, sid), q(ts=INSIDE), INSIDE)
    assert d.approved, d.reason
    out = sim.open_position(proposal(db, sid), d, q(ts=INSIDE), INSIDE)
    pos = dict(db.conn.execute("SELECT * FROM positions WHERE id=?", (out["position_id"],)).fetchone())
    from app.execution.costs import Fill
    px = pos["entry_price"] + 1.0
    sim.close_position(pos, Fill(px, px, 0.0, "test exit"), "manual", UNTIL)
    done = dict(db.conn.execute("SELECT * FROM positions WHERE id=?", (out["position_id"],)).fetchone())
    fills = [dict(r) for r in db.conn.execute(
        "SELECT * FROM simulated_fills WHERE order_id IN (?, ?) ORDER BY id",
        (out["order_id"], done["exit_order_id"]))]
    assert fills[0]["fees_waived"] == 1 and fills[0]["fee_usd"] == 0
    assert fills[1]["fees_waived"] == 0 and fills[1]["fee_usd"] > 0
    assert fills[1]["fee_usd"] == pytest.approx(fills[1]["gross_fee_usd"])
    assert done["fees_waived"] == 1
    assert done["fees_usd"] == pytest.approx(fills[1]["fee_usd"])
    assert done["gross_fees_usd"] == pytest.approx(fills[0]["gross_fee_usd"] + fills[1]["gross_fee_usd"])
    price_diff = (px - pos["entry_price"]) * pos["quantity"]
    assert done["realized_pnl_usd"] == pytest.approx(price_diff - done["fees_usd"])


def test_dashboard_note_during_window_hidden_after(settings, db):
    s = _s(settings, db)
    db.insert("positions", {
        "opened_ts": INSIDE.isoformat(), "closed_ts": INSIDE.isoformat(), "symbol": "SOL-USD",
        "asset_class": "crypto", "strategy": "trend_continuation", "direction": "long",
        "quantity": 10, "entry_price": 100, "stop_loss": 94, "take_profit": 120,
        "exit_price": 101, "fees_usd": 0, "slippage_usd": 0.1, "realized_pnl_usd": 10.0,
        "unrealized_pnl_usd": 0, "status": "closed", "exit_reason": "manual",
        "gross_fees_usd": 1.25, "fees_waived": 1})
    note = fee_test_view(s, db, INSIDE)
    assert note is not None and note["active"]
    assert note["label"] == "Test bez poplatků do ne 29.11 18:00"
    assert note["pnl_without_fees"] == pytest.approx(10.0)
    assert note["pnl_with_fees"] == pytest.approx(10.0 - 1.25)
    assert note["n_trades"] == 1
    assert fee_test_view(s, db, UNTIL) is None
    view = build_view(s, s.db_path, now=INSIDE, live_prices=False)
    assert view["fee_test"]["label"] == note["label"]
    assert build_view(s, s.db_path, now=UNTIL, live_prices=False)["fee_test"] is None


def test_migration_adds_waiver_columns(db):
    cols = {r[1] for r in db.conn.execute("PRAGMA table_info(positions)")}
    assert {"gross_fees_usd", "fees_waived"} <= cols
    fills = {r[1] for r in db.conn.execute("PRAGMA table_info(simulated_fills)")}
    assert {"gross_fee_usd", "fees_waived"} <= fills
    assert "0015_fee_waiver.sql" in {r[0] for r in db.conn.execute("SELECT name FROM schema_migrations")}
