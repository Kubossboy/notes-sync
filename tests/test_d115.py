"""D115: main ledger trades only strategies with a proven positive shadow record."""
from datetime import timedelta

from app.config import load_settings
from app.core.safety import SafeState
from app.learning import scorecard
from app.portfolio.ledger import Ledger
from app.risk.engine import RiskEngine
from app.shadow.engine import ShadowEngine
from tests.test_d104 import NOW as LNOW, pos as learning_pos
from tests.test_risk_execution import NOW, add_signal, env, proposal, q  # noqa: F401
from tests.test_shadow import _fake_trade


def _promote(db, strategy="volume_expansion", n=20, win=5.0, loss=-2.5):
    for i in range(n):
        _fake_trade(db, strategy, win if i % 2 else loss, i)


def test_twenty_good_shadow_trades_go_live_nineteen_do_not(env):
    sh = ShadowEngine(env.s, env.db)
    for i in range(19):
        _fake_trade(env.db, "volume_expansion", 5.0 if i % 2 else -2.5, i)
    assert sh.live_ok("volume_expansion", "crypto") is False
    assert sh.evaluate(NOW) == []
    _fake_trade(env.db, "volume_expansion", 5.0, 19)
    ch = sh.evaluate(NOW)
    assert ch and ch[0]["to"] == "eligible"
    assert sh.live_ok("volume_expansion", "crypto") is True


def test_negative_or_weak_window_stays_shadow_and_demotes(env):
    sh = ShadowEngine(env.s, env.db)
    _promote(env.db, "sr_breakout")
    sh.evaluate(NOW)
    assert sh.status("sr_breakout", "crypto") == "eligible"
    for i in range(20, 40):
        _fake_trade(env.db, "sr_breakout", -2.5, i)
    ch = sh.evaluate(NOW + timedelta(minutes=1))
    assert ch and ch[0]["to"] == "shadow"
    assert sh.live_ok("sr_breakout", "crypto") is False


def test_paper_trade_unvalidated_does_not_bypass_the_live_gate(env):
    s = load_settings(overrides={"paths": {"database": env.s.paths.database},
                                 "validation": {"paper_trade_unvalidated": True},
                                 "execution": {"paper_leverage": 1, "crypto_entry_order": "market"},
                                 "llm": {"enabled": False}})
    risk = RiskEngine(s, env.db, SafeState(env.db), Ledger(s, env.db))
    sid = add_signal(env.db, strategy="momentum_breakout", validation_status="failed", score=80.0)
    d = risk.evaluate(proposal(env.db, sid), q(), NOW)
    assert not d.approved and "strategy_validated_or_forward_test" in d.reason
    _promote(env.db, "momentum_breakout")
    ShadowEngine(s, env.db).evaluate(NOW)
    d2 = risk.evaluate(proposal(env.db, sid), q(), NOW)
    assert d2.approved, d2.reason


def test_scorecard_ignores_d114_backfill_rows(settings, db):
    # five losing "live" rows that are tagged as D114 must not pause the strategy
    for i in range(5):
        pid = learning_pos(db, -1.0, i, strategy="sr_breakout")
        oid = db.insert("order_requests", {
            "ts": LNOW.isoformat(), "client_order_id": f"d114-{i}", "symbol": f"S{i}-USD",
            "asset_class": "crypto", "side": "sell", "order_type": "market", "quantity": 1,
            "execution_mode": "paper", "provider": "internal_sim", "status": "filled",
            "purpose": "exit", "position_id": pid, "reason": "D114 backfill"})
        db.insert("simulated_fills", {"ts": LNOW.isoformat(), "order_id": oid, "fill_price": 99,
                                      "quantity": 1, "fee_usd": 0, "slippage_usd": 0,
                                      "reference_price": 99, "assumptions": "D114 backfill stop_loss"})
    # one real winning trade should be the only one counted
    learning_pos(db, 1.2, 99, strategy="sr_breakout", exit_reason="take_profit")
    card = scorecard.update(db, settings.learning, LNOW)
    rec = card["strategies"]["sr_breakout"]
    assert rec["n"] == 1 and rec["avg_r"] == 1.2 and rec["state"] == "active"


def test_dashboard_labels_live_and_shadow(env):
    from app.dashboard.data import collect
    from app.dashboard.live import strategy_view
    from app.dashboard.server import render
    _promote(env.db, "volume_expansion")
    ShadowEngine(env.s, env.db).evaluate(NOW)
    d = collect(env.s, env.db.path, NOW)
    page = render(d)
    assert "live" in page.lower() and "D115 live gate" in page
    view = strategy_view(d)
    ve = next(r for r in view["rows"] if r["strategy"] == "volume_expansion" and r["asset"] == "crypto")
    assert ve["status"] == "live" and view["live"] >= 1


def test_dashboard_unproven_strategy_is_practice_not_passed_checks(env):
    """D117: a scanner-pass on a shadow-only strategy is not listed under 'Passed all checks'."""
    import json
    from datetime import datetime, timezone

    from app.dashboard.live import SHADOW_PRACTICE, _Ctx, _cycles, _live_keys, _symbol_result, strategy_view
    from app.dashboard.data import collect

    _promote(env.db, "volume_expansion")
    ShadowEngine(env.s, env.db).evaluate(NOW)
    live = _live_keys(collect(env.s, env.db.path, NOW).get("shadow"))
    assert ("crypto", "volume_expansion") in live
    assert ("crypto", "momentum_breakout") not in live

    ctx = _Ctx(env.s)
    sky = _symbol_result(
        {"symbol": "SKY-USD", "signals": [
            {"strategy": "momentum_breakout", "status": "new", "rr_net": 1.333, "score": 70}]},
        "crypto", ctx, live)
    assert sky["result"] == "Shadow" and sky["why"] == SHADOW_PRACTICE
    ve = _symbol_result(
        {"symbol": "HBAR-USD", "signals": [
            {"strategy": "volume_expansion", "status": "executed", "rr_net": 1.5, "score": 80}]},
        "crypto", ctx, live)
    assert ve["result"] == "Signal" and ve["why"] == "Passed all checks and was traded."

    ts = datetime(2026, 11, 30, 14, 33, 39, tzinfo=timezone.utc).isoformat()
    runs = [{
        "id": 1, "scanner": "crypto", "started_ts": ts, "finished_ts": ts,
        "summary_json": json.dumps({"symbols": [
            {"symbol": "SKY-USD", "signals": [
                {"strategy": "momentum_breakout", "status": "new", "rr_net": 1.333, "score": 70}]},
            {"symbol": "FIL-USD", "signals": [
                {"strategy": "sr_breakout", "status": "rejected", "rr_net": 0.63, "score": 32,
                 "reject_reason": "net reward/risk 0.63 < 1.2"}]},
        ]}),
    }]
    cyc = _cycles(runs, {}, ctx, live)
    assert len(cyc) == 1
    assert cyc[0]["passed"] == []
    assert cyc[0]["shadowed"] and cyc[0]["shadowed"][0]["symbol"] == "SKY-USD"
    assert cyc[0]["shadowed"][0]["why"] == SHADOW_PRACTICE
    assert cyc[0]["signals"] == 2
    assert any(x["symbol"] == "FIL-USD" for x in cyc[0]["rejected"])
