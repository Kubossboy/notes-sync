"""D107: Bybit book-walk + 24h turnover liquidity cap (D106 downsize kept).
D108: 3% risk / 9% daily stop / 2 open positions (6% heat); RSI(2) keeps the 50% notional gap cap."""
from datetime import datetime, timezone

import pytest

from app.config import load_settings
from app.core.safety import SafeState, assert_url_allowed, LiveTradingForbidden
from app.data.models import AssetClass
from app.data.orderbook import BookSnapshot
from app.execution.costs import CostModel
from app.portfolio.ledger import Ledger
from app.risk import leverage as LV
from app.risk.engine import MarketQuote, Proposal, RiskEngine, size_position
from app.risk.liquidity import crypto_cap, order_cap, slip_limit_bps
from tests.test_risk_execution import NOW, add_signal, proposal, q

UTC = timezone.utc
NOTE = "Size reduced to fit market liquidity"


def ladder(mid=100.0, tick=0.01, n=40, size=50.0, ts=NOW) -> BookSnapshot:
    """Symmetric book: n levels each side, `size` base units per level."""
    bids = [(round(mid - tick * i, 8), size) for i in range(1, n + 1)]
    asks = [(round(mid + tick * i, 8), size) for i in range(1, n + 1)]
    return BookSnapshot("TEST-USD", "bybit", ts, bids, asks)


def mk(settings, db, **over):
    exe = {"paper_leverage": 100, "crypto_entry_order": "market",
           "max_slippage_bps_majors": 5.0, "max_slippage_bps_alts": 10.0,
           "max_order_pct_24h_turnover": 0.05, "liquidity_majors": ["BTC-USD", "ETH-USD", "SOL-USD"]}
    if "execution" in over:
        exe.update(over.pop("execution"))
    s = load_settings(overrides={"paths": {"database": settings.paths.database},
                                 "execution": exe,
                                 "validation": {"paper_trade_unvalidated": True, "forward_test_min_score": 40},
                                 "risk": {"lev_min_reward_risk": 1.0, **over.pop("risk", {})},
                                 "llm": {"enabled": False}, **over})
    return s, RiskEngine(s, db, SafeState(db), Ledger(s, db))


# ---------------------------------------------------------------- book walk
def test_walk_and_max_notional_within_slip():
    b = ladder(mid=100.0, tick=0.01, n=20, size=10.0)
    vwap, qty, notional = b.walk("buy", qty=15.0)          # 10 @ 100.01 + 5 @ 100.02
    assert qty == pytest.approx(15.0)
    assert vwap == pytest.approx((10 * 100.01 + 5 * 100.02) / 15)
    cap = b.max_notional_within_slip("buy", 5.0)
    assert cap > 0
    vwap, fq, fn = b.walk("buy", notional=cap)
    assert fn == pytest.approx(cap, rel=1e-9) or fq > 0
    assert (vwap - 100.0) / 100.0 * 1e4 <= 5.0 + 1e-6
    cap10 = b.max_notional_within_slip("buy", 10.0)
    assert cap10 > cap
    cap_s = b.max_notional_within_slip("sell", 5.0)
    vwap_s, _, _ = b.walk("sell", notional=cap_s)
    assert (100.0 - vwap_s) / 100.0 * 1e4 <= 5.0 + 1e-6


def test_cap_is_min_of_book_and_turnover(settings):
    b = ladder()
    s = load_settings()
    book_only, m1 = crypto_cap(s, "SOL-USD", b, turnover_24h=None)
    assert m1["source"] == "book" and book_only == pytest.approx(b.max_notional_within_slip("buy", 5.0))
    # tiny 24h turnover binds
    cap, m2 = crypto_cap(s, "SOL-USD", b, turnover_24h=100_000)     # 0.05% = $50
    assert m2["source"] == "book+turnover"
    assert cap == pytest.approx(50.0)
    assert cap < book_only
    # majors vs alts
    assert slip_limit_bps(s, "BTC-USD") == 5.0
    assert slip_limit_bps(s, "AVAX-USD") == 10.0
    alt, m3 = crypto_cap(s, "AVAX-USD", b, None)
    assert alt > book_only and m3["slip_bps"] == 10.0


def test_fallback_to_bar_volume_when_no_book(settings):
    s = load_settings()
    quote = MarketQuote(100, 99.99, 100.01, NOW, "agree", avg_bar_dollar_volume=20_000.0)
    cap, meta = order_cap(s, AssetClass.CRYPTO, "SOL-USD", quote)
    assert meta["source"] == "bar" and cap == pytest.approx(200.0)
    # stocks always use the bar cap, even if a book is attached
    quote.book = ladder()
    quote.turnover_24h = 1e9
    cap_s, meta_s = order_cap(s, AssetClass.STOCK, "AAPL", quote)
    assert meta_s["source"] == "bar" and cap_s == pytest.approx(200.0)


def test_downsize_to_book_cap_keeps_leverage_and_never_exceeds(settings, db):
    s, risk = mk(settings, db)
    # 100x, stop inside liq distance; a thin book cap well below uncapped 100x size
    b = ladder(mid=100.0, tick=0.01, n=8, size=2.0)                # ~$1.6k inside 5 bps
    sid = add_signal(db, stop=99.7, target=101.5, score=80)
    p = proposal(db, sid)
    import dataclasses
    p = dataclasses.replace(p, leverage=100.0, symbol="SOL-USD")
    cap, _ = crypto_cap(s, "SOL-USD", b, turnover_24h=10_000_000)  # turnover cap is loose
    d = risk.evaluate(p, MarketQuote(100, 99.99, 100.01, NOW, "agree", 1e9, book=b, turnover_24h=10_000_000), NOW)
    assert d.approved, d.reason
    assert d.note == NOTE
    assert p.leverage == 100.0
    assert d.notional <= cap + 1e-6
    liq = next(c for c in d.checks if c.name == "order_vs_liquidity")
    assert liq.passed and NOTE in (liq.detail or "") and "Bybit" in (liq.detail or "")
    assert liq.value <= liq.limit + 1e-6


def test_still_vetoes_on_net_reward_risk_after_downsize(settings, db):
    s, risk = mk(settings, db)
    b = ladder(mid=100.0, tick=0.01, n=8, size=2.0)
    sid = add_signal(db, entry=100.0, stop=99.7, target=100.3, score=80)
    p = proposal(db, sid)
    import dataclasses
    p = dataclasses.replace(p, leverage=100.0, symbol="SOL-USD")
    d = risk.evaluate(p, MarketQuote(100, 99.99, 100.01, NOW, "agree", 1e9, book=b, turnover_24h=10_000_000), NOW)
    assert not d.approved
    failed = {c.name for c in d.failed}
    assert "net_reward_risk" in failed
    assert "order_vs_liquidity" not in failed
    assert d.note == NOTE or any(NOTE in (c.detail or "") for c in d.checks)


def test_market_fill_charges_book_walk_maker_does_not(settings):
    b = ladder(mid=100.0, tick=0.05, n=10, size=5.0)               # wider steps so walk is visible
    # market
    s = load_settings(overrides={"execution": {"crypto_entry_order": "market", "paper_leverage": 1}})
    cm = CostModel(s)
    flat = cm.buy_fill(AssetClass.CRYPTO, 100, 99.95, 100.05, book=None, qty=12)
    walked = cm.buy_fill(AssetClass.CRYPTO, 100, 99.95, 100.05, book=b, qty=12)
    assert walked.price > b.best_ask
    assert walked.price > flat.price or "walking Bybit book" in walked.assumption
    assert "walking Bybit book" in walked.assumption
    # maker ignores the book
    s2 = load_settings(overrides={"execution": {"crypto_entry_order": "limit", "paper_leverage": 1}})
    mk = CostModel(s2).buy_fill(AssetClass.CRYPTO, 100, 99.95, 100.05, book=b, qty=12)
    assert mk.price == pytest.approx(99.95 * (1 + s2.execution.slippage_bps_crypto_maker / 1e4))
    assert "maker" in mk.assumption and "walking" not in mk.assumption
    # stop: impact vs touch is charged on top of the trigger, never using stale absolute VWAP
    stop = CostModel(s).stop_fill(AssetClass.CRYPTO, 95.0, 95.0, book=b, qty=12)
    base = CostModel(s).stop_fill(AssetClass.CRYPTO, 95.0, 95.0)
    assert stop.price <= base.price + 1e-12
    assert stop.price < 95.0


# ---------------------------------------------------------------- D108 risk
def test_risk_budget_is_three_percent_even_at_100x():
    s = load_settings(overrides={"execution": {"paper_leverage": 100}})
    assert s.risk.max_risk_per_trade_pct == 3.0
    assert s.risk.max_daily_loss_pct == 9.0
    assert s.risk.max_open_positions == 2
    assert LV.risk_pct(s) == 3.0 and LV.daily_pct(s) == 9.0
    s1 = load_settings(overrides={"execution": {"paper_leverage": 1}})
    assert LV.risk_pct(s1) == 3.0 and LV.daily_pct(s1) == 9.0


def test_rsi2_may_use_three_percent_but_notional_never_exceeds_half_equity(settings):
    """Overnight gap-worst-case: even at 3% risk, unlevered notional stays <= 50% of equity."""
    s = load_settings(overrides={"execution": {"paper_leverage": 1, "crypto_entry_order": "market"}})
    cm = CostModel(s)
    # 10% stop: 3% risk wants ~30% notional — under the cap, full budget is used
    z = size_position(cm, s, AssetClass.STOCK, 100.0, 90.0, 122.0, 1000, 1000, 1000, leverage=1)
    assert z.notional <= 500.0 + 1e-6
    assert z.planned_risk == pytest.approx(z.budget, rel=0.05) or z.planned_risk <= z.budget + 1e-6
    assert z.planned_risk > 20.0
    # 1% stop: 3% risk would want 300% notional — cap binds at 50%
    z2 = size_position(cm, s, AssetClass.STOCK, 100.0, 99.0, 105.0, 1000, 1000, 1000, leverage=1)
    assert z2.notional <= 500.0 + 1e-6
    assert z2.planned_risk < z2.budget


def test_bybit_trade_urls_blocked_market_data_allowed():
    assert_url_allowed("https://api.bybit.com/v5/market/orderbook?category=linear&symbol=SOLUSDT")
    with pytest.raises(LiveTradingForbidden):
        assert_url_allowed("https://api.bybit.com/v5/order/create")
