"""D106: when the order is larger than the 1% bar-volume cap, shrink qty/notional (same leverage) instead of rejecting."""
from datetime import datetime, timezone

import pytest

from app.config import load_settings
from app.core.safety import SafeState
from app.data.models import AssetClass
from app.execution.costs import CostModel
from app.portfolio.ledger import Ledger
from app.risk.engine import MarketQuote, Proposal, RiskEngine, size_position
from tests.test_risk_execution import NOW, add_signal, proposal, q

UTC = timezone.utc
NOTE = "Size reduced to fit market liquidity"


def mk(settings, db, **over):
    s = load_settings(overrides={"paths": {"database": settings.paths.database},
                                 "execution": {"paper_leverage": 100, "crypto_entry_order": "market"},
                                 "validation": {"paper_trade_unvalidated": True, "forward_test_min_score": 40},
                                 "risk": {"lev_min_reward_risk": 1.0}, "llm": {"enabled": False}, **over})
    led = Ledger(s, db)
    return s, RiskEngine(s, db, SafeState(db), led)


def tight_quote(price=100.0, adv=5_000.0):
    """1% cap = $50 — well below the ~$50k–$70k 100x size, so the cap is what binds."""
    return MarketQuote(price, price - 0.01, price + 0.01, NOW, "agree", adv)


def test_size_position_caps_notional_and_floors_qty():
    from app.config import load_settings
    s = load_settings(overrides={"execution": {"paper_leverage": 100, "crypto_entry_order": "market"}})
    cm = CostModel(s)
    free = size_position(cm, s, AssetClass.CRYPTO, 100.0, 99.0, 103.0, 1000, 1000, 1000, leverage=100)
    assert free.notional > 200                                  # uncapped 100x is large
    z = size_position(cm, s, AssetClass.CRYPTO, 100.0, 99.0, 103.0, 1000, 1000, 1000, leverage=100,
                      max_notional=150.0)
    assert z.capped_to == 150.0
    assert z.notional <= 150.0 + 1e-9
    assert z.qty <= 150.0 / 100.0 + 1e-12
    assert z.uncapped_notional == pytest.approx(free.notional)
    # leverage is an input, not a output: cap must not be bypassed by rounding up
    assert z.qty * 100 <= 150.0 + 1e-9


def test_downsize_keeps_leverage_and_never_exceeds_cap(settings, db):
    s, risk = mk(settings, db)
    # Stop inside the 100x liquidation distance (~0.5%); target wide enough for net R:R > 1.
    sid = add_signal(db, stop=99.7, target=101.5, score=80)
    p = proposal(db, sid)
    import dataclasses
    p = dataclasses.replace(p, leverage=100.0)
    adv = 20_000.0                                              # cap = $200
    d = risk.evaluate(p, tight_quote(100.0, adv), NOW)
    assert d.approved, d.reason
    assert d.note == NOTE
    assert p.leverage == 100.0                                  # unchanged
    assert d.notional <= adv * 0.01 + 1e-6
    liq = next(c for c in d.checks if c.name == "order_vs_liquidity")
    assert liq.passed and NOTE in (liq.detail or "")
    assert liq.value <= liq.limit + 1e-9
    ev = db.conn.execute("SELECT approved, details_json FROM risk_evaluations WHERE signal_id=?", (sid,)).fetchone()
    import json
    det = json.loads(ev["details_json"])
    assert ev["approved"] == 1 and det["note"] == NOTE and det["downsized"] is True
    evs = db.conn.execute("SELECT event_type, message FROM system_events WHERE event_type='size_reduced_liquidity'").fetchall()
    assert evs and NOTE in evs[0]["message"] and "100x" in evs[0]["message"]


def test_still_vetoes_on_net_reward_risk_after_downsize(settings, db):
    """A thin target still fails the R:R rail after the cap; liquidity is no longer the reason."""
    s, risk = mk(settings, db)
    # stop/target so close that after fees net R:R is well under 1.0
    sid = add_signal(db, entry=100.0, stop=99.7, target=100.3, score=80)
    p = proposal(db, sid)
    import dataclasses
    p = dataclasses.replace(p, leverage=100.0)
    d = risk.evaluate(p, tight_quote(100.0, 20_000.0), NOW)
    assert not d.approved
    failed = {c.name for c in d.failed}
    assert "net_reward_risk" in failed
    assert "order_vs_liquidity" not in failed                   # cap applied; R:R still vetoes
    liq = next(c for c in d.checks if c.name == "order_vs_liquidity")
    assert liq.passed and NOTE in (liq.detail or "")
    assert d.notional <= 200.0 + 1e-6


def test_rejects_when_the_capped_order_is_below_min_notional(settings, db):
    s, risk = mk(settings, db, execution={"paper_leverage": 100, "crypto_entry_order": "market",
                                           "min_notional_usd": 50, "max_order_pct_bar_dollar_volume": 1.0})
    sid = add_signal(db, stop=99.7, target=101.5, score=80)
    p = proposal(db, sid)
    import dataclasses
    p = dataclasses.replace(p, leverage=100.0)
    d = risk.evaluate(p, tight_quote(100.0, adv=1_000.0), NOW)  # cap = $10 < min $50
    assert not d.approved
    assert "min_notional" in {c.name for c in d.failed}
    assert "order_vs_liquidity" not in {c.name for c in d.failed}
    assert d.notional <= 10.0 + 1e-6


def test_under_the_cap_nothing_changes(settings, db):
    """Default test ADV is $10m (cap $100k) — a 1x $2.50-risk order must not be tagged as reduced."""
    from tests.test_risk_execution import q as fat
    s, risk = mk(settings, db, execution={"paper_leverage": 1, "crypto_entry_order": "market"})
    sid = add_signal(db, score=80)
    d = risk.evaluate(proposal(db, sid), fat(), NOW)
    assert d.approved, d.reason
    assert d.note is None
    liq = next(c for c in d.checks if c.name == "order_vs_liquidity")
    assert liq.passed and NOTE not in (liq.detail or "")
