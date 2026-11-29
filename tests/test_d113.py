"""D113: min score 60; scanner no longer rejects thin depth; hard spread cap 20 bps."""
from datetime import datetime, timezone

import pandas as pd
import pytest

from app.config import load_settings
from app.data.models import AssetClass
from app.data.orderbook import BookSnapshot
from app.scanners.scoring import liquidity_assessment
from app.strategies.base import StrategyContext
from tests.test_scanner import NOW, make

C = AssetClass.CRYPTO
UTC = timezone.utc


def _book(symbol="SEI-USD", mid=0.15, spread_bps=10.4, depth_usd=25_972.0, ts=None):
    half = mid * spread_bps / 1e4 / 2
    size = depth_usd / mid
    return BookSnapshot(symbol, "bybit", ts or datetime(2026, 11, 29, 19, 47, tzinfo=UTC),
                        [(mid - half, size)], [(mid + half, size)])


def _ctx(book, symbol="SEI-USD"):
    mid = (book.bids[0][0] + book.asks[0][0]) / 2 if book else 0.15
    df = pd.DataFrame([{"open": mid, "high": mid, "low": mid, "close": mid, "volume": 1.0}])
    return StrategyContext(symbol, C, "15m", df, book=book)


def test_default_min_score_is_60_and_spread_cap_is_20():
    s = load_settings()
    assert s.scoring.min_score_to_trade == 60
    assert s.scanner.crypto_max_spread_bps == 20.0
    assert s.scanner.crypto_min_depth_usd_05 == 50_000


def test_thin_depth_and_spread_under_20_are_not_scanner_rejects(settings):
    """Sunday 20:47 SEI volume_expansion: 10.4 bps and $25,972 depth used to be a hard skip."""
    s = load_settings(overrides={"paths": {"database": str(settings.paths.database),
                                           "log_dir": settings.paths.log_dir}})
    book = _book()
    liq = liquidity_assessment(_ctx(book), s, book.spread_bps)
    assert liq["problems"] == []
    assert liq["ask_depth_05_usd"] < 50_000 and liq["ask_depth_05_usd"] > 20_000
    assert liq["spread_bps"] == pytest.approx(10.4, abs=0.05)
    assert liq["score"] is not None and liq["score"] < 50


def test_spread_above_20_bps_is_still_rejected(settings):
    s = load_settings(overrides={"paths": {"database": str(settings.paths.database),
                                           "log_dir": settings.paths.log_dir}})
    book = _book(spread_bps=20.1, depth_usd=200_000)
    liq = liquidity_assessment(_ctx(book), s, book.spread_bps)
    assert any(p.startswith("spread ") and "> 20" in p for p in liq["problems"])
    assert not any("depth within" in p for p in liq["problems"])


def test_missing_order_book_is_still_rejected(settings):
    s = load_settings(overrides={"paths": {"database": str(settings.paths.database),
                                           "log_dir": settings.paths.log_dir}})
    liq = liquidity_assessment(_ctx(None), s, None)
    assert liq["problems"] == ["no order book"]
    assert liq["score"] is None


def test_scanner_passes_thin_book_through_to_signals(settings, db, monkeypatch):
    sc, _ = make(settings, db, monkeypatch)
    thin = _book("BTC-USD", mid=100.0, spread_bps=10.4, depth_usd=18_741, ts=NOW)
    monkeypatch.setattr(sc, "_book", lambda *a, **k: thin)
    rep = sc.run(C, ["BTC-USD"], "live", now=NOW)
    sym = rep["symbols"][0]
    assert "skipped" not in sym
    assert sym["liquidity"]["problems"] == []
    assert any(s["status"] != "rejected" or "depth within" not in (s.get("reject_reason") or "")
               for s in sym["signals"]) or sym["signals"] or sym["no_setup"]
    for s in sym.get("signals", []):
        reason = s.get("reject_reason") or ""
        assert "depth within" not in reason
        assert "spread " not in reason or "> 20" in reason
