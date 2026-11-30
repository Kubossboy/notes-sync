"""Keep the state DB small (GitHub rejects files > 100 MB; the state branch stores it gzip-compressed).

Pruned (low-value, rebuildable caches / logs only):
- raw intraday candle cache older than `days` (stale fallback only; backtests use var/history)
- per-symbol scan summaries older than `summary_days` (dashboard shows 24 h; the scan_runs row itself is kept)
- order-book snapshots older than `days`
- agent reviews older than `agent_days`
Never pruned (append-only audit tables are protected by DB triggers): positions, orders, fills, signals, shadow ledger, strategy status, reviews, risk journal, news.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

# GitHub hard limit is 100 MB; fail loudly well before it.
STATE_LIMIT_BYTES = 90_000_000


def prune(db, days: float = 3.0, now: datetime | None = None, agent_days: float = 14.0,
          summary_days: float = 1.0) -> dict:
    now = now or datetime.now(timezone.utc)
    cut = (now - timedelta(days=days)).isoformat()
    scut = (now - timedelta(days=summary_days)).isoformat()
    acut = (now - timedelta(days=agent_days)).isoformat()
    ex = db.conn.execute
    c1 = ex("DELETE FROM market_observations WHERE kind='candle' AND timeframe IN ('1m','5m','15m','1h') "
            "AND source_ts < ?", (cut,)).rowcount
    c2 = ex("UPDATE scan_runs SET summary_json=NULL WHERE started_ts < ? AND summary_json IS NOT NULL",
            (scut,)).rowcount
    c3 = ex("DELETE FROM agent_reviews WHERE ts < ?", (acut,)).rowcount     # D105
    c5 = ex("DELETE FROM orderbook_snapshots WHERE ts < ?", (cut,)).rowcount
    db.conn.commit()
    db.conn.execute("VACUUM")
    return {"candles_deleted": c1, "scan_summaries_cleared": c2, "agent_reviews_deleted": c3,
            "book_snapshots_deleted": c5}
