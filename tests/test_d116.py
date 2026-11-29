"""D116: 50% partial take-profit at +1R; breakeven stays at +1.0R (0.5/0.75 lost the backtest)."""
from datetime import timedelta

import pytest

from app.execution.costs import CostModel
from app.execution.management import RULES, Action, decide
from app.execution.simulator import PaperSimulator
from tests.test_risk_execution import NOW, env, open_btc  # noqa: F401
from tests.test_trade_management import NONEWS, bars, pos


def test_default_breakeven_stays_at_one_r_and_partial_fires_once(settings):
    c = CostModel(settings)
    assert RULES.breakeven_r == 1.0 and RULES.partial_tp_r == 1.0 and RULES.partial_frac == 0.5
    up = [100 + i * 0.05 for i in range(40)]
    # +1.1 R: both partial and breakeven
    acts = decide(pos(), bars(up), 101.1, NONEWS, c, NOW)
    kinds = [(a.kind, a.rule) for a in acts]
    assert ("partial", "partial_tp") in kinds
    assert any(a.kind == "stop" and a.rule == "breakeven" for a in acts)
    # already taken: no second partial
    acts2 = decide(pos(partial_qty=1.25), bars(up), 101.1, NONEWS, c, NOW)
    assert all(a.kind != "partial" for a in acts2)
    # below +1 R: no partial, no breakeven
    acts3 = decide(pos(), bars(up), 100.4, NONEWS, c, NOW)
    assert all(a.kind not in ("partial", "stop") or a.rule != "breakeven" for a in acts3)


def test_close_partial_reduces_qty_books_pnl_and_final_close_includes_it(env):
    open_btc(env)   # entry 100, stop 99, target 105, qty from risk engine
    row = dict(env.db.conn.execute("SELECT * FROM positions WHERE status='open'").fetchone())
    sim = PaperSimulator(env.s, env.db, env.safe, env.led)
    half = row["quantity"] / 2
    res = sim.close_partial(row, half, 101.0, NOW + timedelta(minutes=15))
    assert res["status"] == "open" and res["quantity"] == pytest.approx(half)
    cur = dict(env.db.conn.execute("SELECT * FROM positions WHERE id=?", (row["id"],)).fetchone())
    assert cur["status"] == "open" and cur["quantity"] == pytest.approx(half)
    assert cur["partial_qty"] == pytest.approx(half) and cur["realized_partial_usd"] != 0
    # ledger includes the partial in realized / cash
    st = env.led.state(NOW + timedelta(minutes=15), marks={cur["symbol"]: 101.0})
    assert st.realized_total == pytest.approx(cur["realized_partial_usd"], abs=1e-6)
    # full close later: total PnL is remainder + already booked partial
    from app.execution.costs import Fill
    done = sim.close_position(cur, Fill(99.0, 99.0, 0.0, "test stop"), "stop_loss", NOW + timedelta(minutes=30))
    closed = dict(env.db.conn.execute("SELECT * FROM positions WHERE id=?", (row["id"],)).fetchone())
    assert closed["status"] == "closed"
    assert closed["realized_pnl_usd"] == pytest.approx(done["pnl"])
    # total includes the earlier partial (otherwise a stop on the remainder would ignore the +1R scalp)
    assert closed["realized_pnl_usd"] == pytest.approx(cur["realized_partial_usd"] + (done["pnl"] - cur["realized_partial_usd"]))
    assert closed["realized_pnl_usd"] != pytest.approx(cur["realized_partial_usd"])  # remainder moved the number


def test_cannot_add_to_a_position_after_partial(env):
    import sqlite3
    open_btc(env)
    pid = env.db.conn.execute("SELECT id FROM positions").fetchone()[0]
    env.db.conn.execute("UPDATE positions SET quantity=quantity*0.5 WHERE id=?", (pid,))
    with pytest.raises(sqlite3.DatabaseError):
        env.db.conn.execute("UPDATE positions SET quantity=quantity+1 WHERE id=?", (pid,))
