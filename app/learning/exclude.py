"""Helpers that keep counterfactual ledger rows out of live learning / promotion stats.

D114 paper backfill trades are real rows on the main ledger (equity includes them) but they were
not live decisions, so D104/D115/D116 scorecards and auto-revert ignore them.
Identified by event_type d114_backfill tags on fills and risk evaluations (positions themselves
are append-only and were not rewritten with a flag).
"""
from __future__ import annotations

# SQL predicate: the position id is not a D114 backfill row.
NOT_D114_SQL = """
id NOT IN (
  SELECT orq.position_id FROM order_requests orq
  JOIN simulated_fills sf ON sf.order_id = orq.id
  WHERE sf.assumptions LIKE '%D114 backfill%' AND orq.position_id IS NOT NULL
)
AND (signal_id IS NULL OR signal_id NOT IN (
  SELECT signal_id FROM risk_evaluations WHERE reason = 'D114 backfill' AND signal_id IS NOT NULL
))
"""


def d114_position_ids(db) -> set[int]:
    ids: set[int] = set()
    try:
        for r in db.conn.execute(
            "SELECT DISTINCT orq.position_id FROM order_requests orq "
            "JOIN simulated_fills sf ON sf.order_id=orq.id "
            "WHERE sf.assumptions LIKE '%D114 backfill%' AND orq.position_id IS NOT NULL"
        ):
            if r[0] is not None:
                ids.add(int(r[0]))
        for r in db.conn.execute(
            "SELECT DISTINCT p.id FROM positions p "
            "JOIN risk_evaluations re ON re.signal_id = p.signal_id "
            "WHERE re.reason = 'D114 backfill' AND p.signal_id IS NOT NULL"
        ):
            if r[0] is not None:
                ids.add(int(r[0]))
    except Exception:
        pass
    return ids
