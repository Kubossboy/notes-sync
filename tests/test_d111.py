"""D111: bar-boundary candle glitches must not halt the bot; SAFE STATE only after
persistent core-symbol failures or two core symbols failing together."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.core.safety import SafeState
from app.data.engine import MarketDataEngine
from app.data.models import AssetClass
from app.data.providers.base import ProviderError
from app.config import load_settings
from app.data.validation import repair_boundary_candles, validate_candles
from tests.fakes import FakeProvider, bars
from tests.test_engine import make

UTC = timezone.utc
# The 29.11 06:15 Prague halt: 05:00 UTC 15m bar still marked forming, next bar already present.
GLITCH_BAR = datetime(2026, 11, 29, 5, 0, tzinfo=UTC)
SCAN_NOW = datetime(2026, 11, 29, 5, 15, 0, 470000, tzinfo=UTC)   # cycle start
SCAN_CLOCK = datetime(2026, 11, 29, 5, 15, 1, 366000, tzinfo=UTC)  # halt timestamp


def _btc_15m(n=20, end=None, forming=True):
    return bars("BTC-USD", n=n, tf_s=900, end=end or (GLITCH_BAR + timedelta(minutes=15)),
                forming=forming)


def _glitch_series():
    """Exact 06:15 shape: 05:00 bar still flagged incomplete, 05:15 already the last bar."""
    cs = _btc_15m()
    assert cs[-2].open_time == GLITCH_BAR and cs[-1].open_time == GLITCH_BAR + timedelta(minutes=15)
    assert cs[-2].is_complete and not cs[-1].is_complete
    cs[-2] = replace(cs[-2], is_complete=False)
    return cs


def test_repair_retags_closed_mid_series_bar():
    cs = _glitch_series()
    cfg = load_settings().data
    issues, _ = validate_candles(cs, "15m", AssetClass.CRYPTO, cfg, SCAN_NOW, clock=SCAN_CLOCK)
    assert any("incomplete candle is not the last" in i for i in issues)
    fixed, _notes = repair_boundary_candles(cs, "15m", SCAN_NOW)
    assert fixed[-2].open_time == GLITCH_BAR and fixed[-2].is_complete
    assert not any("incomplete candle is not the last" in i for i in
                   validate_candles(fixed, "15m", AssetClass.CRYPTO, cfg, SCAN_NOW, clock=SCAN_CLOCK)[0])


def test_repair_drops_premature_next_bar():
    early = datetime(2026, 11, 29, 5, 14, 59, tzinfo=UTC)
    cs = _glitch_series()  # 05:00 forming, 05:15 present
    fixed, notes = repair_boundary_candles(cs, "15m", early)
    assert any("premature" in n for n in notes)
    assert fixed[-1].open_time == GLITCH_BAR and not fixed[-1].is_complete
    assert all(c.open_time <= GLITCH_BAR for c in fixed)


def test_0615_btc_glitch_does_not_halt(settings, db, monkeypatch):
    """Replay of the Sun 29.11 06:15 Europe/Prague Binance BTC-USD halt."""
    monkeypatch.setattr("app.data.engine.wall_clock", lambda: SCAN_CLOCK)
    monkeypatch.setattr("app.data.validation.wall_clock", lambda: SCAN_CLOCK)
    glitch = _glitch_series()
    # Binance has the glitch; Coinbase/Kraken are already correctly tagged (as in the live books).
    good = _btc_15m()
    eng, safe = make(settings, db,
                     binance=FakeProvider("binance", glitch),
                     coinbase=FakeProvider("coinbase", good),
                     kraken=FakeProvider("kraken", good))
    r = eng.get_candles("BTC-USD", "15m", now=SCAN_NOW)
    assert safe.trading_allowed(), safe.status().reason
    assert not r.halted
    assert r.series.issues == [] or not any("quarantined:" in i for i in r.series.issues)
    # Even a Binance-only fetch would be repaired and accepted
    eng_b, safe_b = make(settings, db,
                         binance=FakeProvider("binance", _glitch_series()),
                         coinbase=FakeProvider("coinbase", exc=ProviderError("down")),
                         kraken=FakeProvider("kraken", exc=ProviderError("down")))
    r_b = eng_b.get_candles("BTC-USD", "15m", now=SCAN_NOW)
    assert safe_b.trading_allowed(), safe_b.status().reason
    assert not r_b.halted
    assert r_b.series.source == "binance"
    assert any(c.open_time == GLITCH_BAR and c.is_complete for c in r_b.series.candles)


def test_persistent_all_sources_down_halts_on_fifth_scan(settings, db):
    down = {n: FakeProvider(n, exc=ProviderError("down")) for n in ("coinbase", "kraken", "binance")}
    eng, safe = make(settings, db, **down)
    for i in range(4):
        r = eng.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
        assert safe.trading_allowed(), (i, safe.status().reason)
        assert not r.halted
    r = eng.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    assert r.halted and not safe.trading_allowed()
    assert "no valid market data for BTC-USD" in (safe.status().reason or "")


def test_strike_persists_across_engine_restart(settings, db):
    down = {n: FakeProvider(n, exc=ProviderError("down")) for n in ("coinbase", "kraken", "binance")}
    for _ in range(4):
        eng, safe = make(settings, db, **down)
        eng.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
        assert safe.trading_allowed()
    eng, safe = make(settings, db, **down)
    r = eng.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    assert r.halted and not safe.trading_allowed()


def test_two_core_symbols_failing_together_halts(settings, db):
    down = {n: FakeProvider(n, exc=ProviderError("down")) for n in ("coinbase", "kraken", "binance")}
    eng, safe = make(settings, db, **down)
    eng.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    assert safe.trading_allowed()
    r = eng.get_candles("ETH-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    assert r.halted and not safe.trading_allowed()
    assert "ETH-USD" in (safe.status().reason or "")


def test_success_clears_strikes(settings, db):
    down = {n: FakeProvider(n, exc=ProviderError("down")) for n in ("coinbase", "kraken", "binance")}
    eng, safe = make(settings, db, **down)
    for _ in range(4):
        eng.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    # recover
    eng2, safe2 = make(settings, db)  # default fakes are healthy
    r = eng2.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, 30, tzinfo=UTC))
    assert safe2.trading_allowed() and not r.halted
    # four more failures must not halt (counter was reset)
    eng3, safe3 = make(settings, db, **down)
    for i in range(4):
        eng3.get_candles("BTC-USD", "5m", now=datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
        assert safe3.trading_allowed(), i


def test_fee_window_extended_to_monday(settings):
    from app.config import load_settings
    from app.dashboard.live import fee_test_label
    from zoneinfo import ZoneInfo
    s = load_settings()
    until = s.fees.disabled_until
    assert until == datetime(2026, 11, 30, 18, 0, tzinfo=ZoneInfo("Europe/Prague"))
    assert fee_test_label(until) == "Test bez poplatků a skluzu do po 30.11 18:00"
    assert s.fees_off(datetime(2026, 11, 29, 18, 0, tzinfo=ZoneInfo("Europe/Prague")))  # old deadline, still off
    assert not s.fees_off(datetime(2026, 11, 30, 18, 0, tzinfo=ZoneInfo("Europe/Prague")))
