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


def test_0017_migrates_ledger_that_already_has_closed_shadow_rows(tmp_path):
    """0017 must not UPDATE closed shadow rows (they are immutable)."""
    from datetime import datetime, timezone
    from app.database.db import Database, MIGRATIONS_DIR, _split_sql, utcnow
    d = Database(tmp_path / "pre.sqlite3")
    d.conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_ts TEXT NOT NULL)")
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if f.name.startswith("0017"):
            continue
        d.conn.execute("BEGIN IMMEDIATE")
        for stmt in _split_sql(f.read_text(encoding="utf-8")):
            d.conn.execute(stmt)
        d.conn.execute("INSERT INTO schema_migrations(name, applied_ts) VALUES (?,?)", (f.name, utcnow()))
        d.conn.execute("COMMIT")
    now = datetime(2026, 11, 29, tzinfo=timezone.utc).isoformat()
    d.insert("signals", {"ts": now, "symbol": "BTC-USD", "asset_class": "crypto", "strategy": "volume_expansion",
                         "direction": "long", "status": "executed", "signal_key": "m17"})
    d.insert("shadow_positions", {
        "opened_ts": now, "signal_id": 1, "symbol": "BTC-USD", "asset_class": "crypto",
        "strategy": "volume_expansion", "entry_price": 100, "stop_loss": 99, "take_profit": 103,
        "quantity": 2.5, "planned_risk_usd": 2.5, "entry_fee_usd": 0, "status": "closed",
        "closed_ts": now, "exit_price": 103, "pnl_usd": 5, "r_multiple": 2})
    # applying 0017 (and the rest) must succeed
    done = d.migrate()
    assert any(name.startswith("0017") for name in done)
    d.close()
