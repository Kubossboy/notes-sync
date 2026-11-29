"""D112: news ingest must still run after D109 started defaulting a clock in Scanner.run."""
from datetime import datetime, timezone

from app.data.models import AssetClass
from tests.test_scanner import make

UTC = timezone.utc
CLOCK = datetime(2026, 11, 29, 20, 0, tzinfo=UTC)


class _FakeNews:
    def __init__(self, refresh=True):
        self.refresh = refresh
        self.ingest_calls: list = []
        self.refresh_calls: list = []

    def needs_refresh(self, now=None):
        self.refresh_calls.append(now)
        return self.refresh

    def ingest(self, now=None):
        self.ingest_calls.append(now)
        return {"ok": 1, "failed": 0, "new": 0, "seen": 0, "sources": {}}

    def health(self, now=None):
        return {"healthy": True, "age_minutes": 0, "reason": None, "last_run": (now or CLOCK).isoformat()}


def _scan(settings, db, monkeypatch, news, now):
    sc, _ = make(settings, db, monkeypatch)
    sc.news = news
    # Isolate the ingest gate from symbol work (symbol_context is not under test).
    monkeypatch.setattr(sc, "_scan_symbol", lambda *a, **k: {"symbol": "BTC-USD", "skipped": "test"})
    return sc.run(AssetClass.CRYPTO, ["BTC-USD"], "research", now=now)


def test_stale_news_is_ingested_when_now_is_passed(settings, db, monkeypatch):
    """Regression: D109 set `now` at the start of run(), so `if now is None and needs_refresh()` never fired."""
    news = _FakeNews(refresh=True)
    rep = _scan(settings, db, monkeypatch, news, CLOCK)
    assert news.refresh_calls == [CLOCK]
    assert news.ingest_calls == [CLOCK]
    assert rep["news"]["ingested"] is True
    assert rep["news"]["ok"] == 1
    assert rep["news"]["health"]["healthy"] is True


def test_fresh_news_is_not_reingested(settings, db, monkeypatch):
    news = _FakeNews(refresh=False)
    rep = _scan(settings, db, monkeypatch, news, CLOCK)
    assert news.refresh_calls == [CLOCK]
    assert news.ingest_calls == []
    assert rep["news"].get("ingested") is not True
    assert rep["news"]["health"]["healthy"] is True


def test_defaulted_clock_still_ingests_when_caller_omits_now(settings, db, monkeypatch):
    news = _FakeNews(refresh=True)
    _scan(settings, db, monkeypatch, news, now=None)
    assert len(news.refresh_calls) == 1 and news.refresh_calls[0] is not None
    assert news.ingest_calls == news.refresh_calls
