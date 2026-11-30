"""View model for the public dashboard (static/atlas.html reads data.json). Plain English, no raw codes.

Read-only: uses the same collector as the local dashboard plus the scan_runs journal, so every trade cycle's
scans, signals and rejected candidates (with readable reasons and timestamps) are visible.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.dashboard.data import ReadOnlyDB, _rows, collect
from app.dashboard.plain import exit_reason, explain, sentiment, strategy


def tv_symbol(symbol: str, asset_class: str) -> str:
    """TradingView symbol for the embedded widget (crypto: Binance USDT spot, every pair in the universe is listed)."""
    if asset_class == "crypto" or symbol.endswith("-USD"):
        return "BINANCE:" + symbol.split("-")[0] + "USDT"
    return symbol


def _ts(r: dict) -> str:
    return r.get("finished_ts") or r.get("started_ts") or ""


class _Ctx:
    def __init__(self, settings: Settings):
        sc = settings.scanner
        self.tf = {"stock": sc.stock_timeframe, "crypto": sc.crypto_timeframe}
        t = sc.stock_strategies.get("opening_range_breakout")
        self.orb = int((t.params or {}).get("max_minutes_after_open", 120)) if t else 120

    def why(self, reason, scanner: str) -> str:
        return explain(reason, self.tf.get(scanner, "15m"), self.orb)


def _trend(t):
    return {"up": "Rising", "down": "Falling", "range": "Sideways"}.get(t or "", t or "–")


# D117: unproven strategies that pass scanner checks are practice (shadow) only — never
# shown as a bare "Passed all checks" with no explanation.
SHADOW_PRACTICE = ("Passed checks, but this strategy is not proven yet – "
                   "recorded as practice (shadow) trade only")


def _live_keys(shadow_rows) -> set[tuple[str, str]]:
    """(asset_class, strategy) pairs currently passing the D115 live gate."""
    return {(r.get("asset"), r.get("strategy")) for r in (shadow_rows or []) if r.get("status") == "eligible"}


def _symbol_result(sym: dict, scanner: str, ctx: _Ctx, live: set[tuple[str, str]] | None = None) -> dict:
    sigs = sym.get("signals") or []
    ind = sym.get("indicators") or {}
    out = {"symbol": sym.get("symbol"), "market": "Crypto" if scanner == "crypto" else "Stock",
           "price": ind.get("close"), "rsi": ind.get("rsi14"), "trend": _trend(sym.get("trend")), "rr": None}
    if sym.get("skipped"):
        return out | {"result": "Skipped", "tone": "neutral", "why": ctx.why(sym["skipped"], scanner)}
    if sigs:
        best = max(sigs, key=lambda g: (g.get("status") != "rejected", g.get("rr_net") or -9))
        if best.get("status") == "rejected":
            return out | {"result": "Rejected", "tone": "bad", "strategy": strategy(best.get("strategy")),
                          "rr": best.get("rr_net"), "score": best.get("score"),
                          "why": ctx.why(best.get("reject_reason"), scanner)}
        if best.get("status") == "executed":
            why = "Passed all checks and was traded."
            result, tone = "Signal", "good"
        elif (scanner, best.get("strategy")) not in (live or set()):
            why = SHADOW_PRACTICE
            result, tone = "Shadow", "neutral"
        else:
            why = "Passed all checks."
            result, tone = "Signal", "good"
        return out | {"result": result, "tone": tone, "strategy": strategy(best.get("strategy")),
                      "rr": best.get("rr_net"), "score": best.get("score"), "why": why}
    ns = [(k, v) for k, v in (sym.get("no_setup") or {}).items() if v != "disabled in config"]
    # the most telling reason first: time-window / news-only strategies say little about the chart itself
    weak = ("after open > window", "opening-range", "VERIFIED positive catalyst", "stored book snapshots")
    ns.sort(key=lambda kv: any(w in str(kv[1]) for w in weak))
    return out | {"result": "No setup", "tone": "neutral",
                  "why": ctx.why(ns[0][1], scanner) if ns else "No strategy found a trade."}


def _cycles(runs: list[dict], executed_by_run: dict, ctx: _Ctx, live: set[tuple[str, str]] | None = None,
            limit: int = 10) -> list[dict]:
    """One row per trade cycle (a stock scan + a crypto scan started within ~2 min), newest first."""
    groups: list[list[dict]] = []
    for r in runs:                                   # runs are newest first
        g = groups[-1] if groups else None
        if g and r["scanner"] not in {x["scanner"] for x in g} and \
                abs((datetime.fromisoformat(g[0]["started_ts"]) - datetime.fromisoformat(r["started_ts"])).total_seconds()) < 120:
            g.append(r)
        else:
            if len(groups) >= limit:
                break
            groups.append([r])
    out = []
    for g in groups:
        rows, counts = [], {"stock": 0, "crypto": 0}
        for r in g:
            for s in json.loads(r["summary_json"] or "{}").get("symbols", []):
                counts[r["scanner"]] = counts.get(r["scanner"], 0) + 1
                rows.append(_symbol_result(s, r["scanner"], ctx, live) | {"ts": _ts(r)})
        entries = [e for r in g for e in executed_by_run.get(r["id"], [])]
        rejected = [x for x in rows if x["result"] == "Rejected"]
        passed = [x for x in rows if x["result"] == "Signal"]
        shadowed = [x for x in rows if x["result"] == "Shadow"]
        best = max(rejected, key=lambda x: x["rr"] if x["rr"] is not None else -9) if rejected else None
        common = Counter(x["why"] for x in rows if x["result"] in ("No setup", "Skipped")).most_common(3)
        parts = []
        if counts.get("stock"):
            parts.append(f"{counts['stock']} stocks")
        if counts.get("crypto"):
            parts.append(f"{counts['crypto']} crypto")
        out.append({
            "ts": max(_ts(r) for r in g), "pairs": len(rows), "what": " + ".join(parts) or "nothing",
            "signals": len(passed) + len(rejected) + len(shadowed), "entries": len(entries),
            "passed": passed, "rejected": rejected, "shadowed": shadowed,
            "entered": entries, "best": best,
            "common": [{"why": w, "n": n} for w, n in common],
            "symbols": [x["symbol"] for x in rows]})
    return out



def strategy_view(d: dict) -> dict:
    """D115: live vs shadow status for the dashboard (crypto first; then stocks)."""
    rows = []
    for r in d.get("shadow") or []:
        pf, ar = r.get("window_pf"), r.get("expectancy_r")
        live = r.get("status") == "eligible"
        rows.append({
            "asset": r.get("asset"), "strategy": r.get("strategy"),
            "status": "live" if live else "shadow",
            "n": r.get("n") or 0, "window_n": r.get("window_n") or 0,
            "target": r.get("target") or 20,
            "pf": None if pf in (None, float("inf")) else round(float(pf), 2),
            "avg_r": None if ar is None else round(float(ar), 2),
            "open": r.get("open") or 0,
        })
    rules = d.get("shadow_rules") or {}
    live_n = sum(1 for r in rows if r["status"] == "live")
    return {"rows": rows, "live": live_n, "rules": {
        "min_trades": rules.get("min_trades", 20), "promote_pf": rules.get("promote_pf", 1.1),
        "demote_pf": rules.get("demote_pf", 1.1)}}


def learning_view(db) -> dict:
    """D104 'Learning' card: parameter changes (var/params.json), pauses / size changes, lessons, loss causes."""
    from app.learning import params as LP
    from app.learning.review import CAUSE_TEXT
    out = {"changes": [], "events": [], "lessons": [], "causes": [], "weekly": None, "reviewed": 0}
    try:
        doc = LP.load()
        out["changes"] = [{"ts": h["ts"], "text": LP.sentence(h)} for h in reversed(doc["history"][-6:])]
        lr = doc.get("last_run")
        if lr:
            s = "; ".join(f"{'Overnight dip-buy' if g == 'rsi2_swing' else 'crypto'}: {d}" for g, d in lr["summary"].items())
            out["weekly"] = {"ts": lr["ts"], "text": s}
        tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "learning_events" in tables:
            out["events"] = [{"ts": r["ts"], "text": r["detail"]} for r in db.conn.execute(
                "SELECT ts, detail FROM learning_events ORDER BY id DESC LIMIT 6")]
            out["lessons"] = [{"ts": r["ts"], "text": f"{r['symbol']}: {r['lesson']}"} for r in db.conn.execute(
                "SELECT ts, symbol, lesson FROM trade_reviews WHERE lesson IS NOT NULL ORDER BY id DESC LIMIT 3")]
            cnt: dict = {}
            for (c,) in db.conn.execute("SELECT causes FROM trade_reviews WHERE outcome='loss' ORDER BY id DESC LIMIT 50"):
                for t in (c or "").split(","):
                    if t:
                        cnt[t] = cnt.get(t, 0) + 1
            out["causes"] = [{"text": CAUSE_TEXT.get(k, k), "n": v} for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:4]]
            out["reviewed"] = db.conn.execute("SELECT COUNT(*) FROM trade_reviews").fetchone()[0]
    except Exception:
        pass
    return out


def _agent_item(r: dict, verdicts: dict, cons: dict, final: dict, tag: str, ts, market: str, **extra) -> dict:
    from app.agents.analysts import LABEL
    order = ["market", "technical", "news", "strategy", "risk"]
    agents = [{**{k: verdicts[a].get(k) for k in ("score", "stance", "reason", "hard")}, "agent": a,
               "label": LABEL[a]} for a in order if a in verdicts]
    by = final.get("by")
    return {"symbol": r["symbol"], "market": market, "strategy": strategy(r["strategy"]), "tag": tag, "ts": ts,
            "consensus": cons, "agents": agents,
            "final": {"decision": final["decision"], "by": by, "by_label": LABEL.get(by, "Consensus" if by == "consensus"
                      else "Scanner" if by == "scanner" else by), "reason": final.get("reason"),
                      "size": final.get("mult")}} | extra


def agents_view(db, settings: Settings, now: datetime, ctx: _Ctx | None = None) -> dict:
    """D105 'Analyst team': stored reviews of recent candidates + the live/last trade + best near-misses (re-scored
    now, labelled as previews). Read-only; the Risk Engine's verdict is always the last row."""
    from app.agents import team as TM
    from app.agents.analysts import Verdict
    from app.agents.consensus import combine, final_call
    a = settings.agents
    out = {"enabled": a.enabled, "enforce": a.enforce, "items": [], "trade": None}
    if not a.enabled:
        return out
    day_ago = (now - timedelta(hours=24)).isoformat()
    mk = lambda ac: "Crypto" if ac == "crypto" else "Stock"
    try:
        stored = _rows(db, "SELECT * FROM agent_reviews WHERE ts >= ? ORDER BY ts DESC LIMIT 60", (day_ago,))
    except Exception:
        stored = []
    seen = set()

    def from_store(r, tag):
        v = json.loads(r["verdicts_json"])
        cons = {"score": r["consensus_score"], "stance": r["consensus_stance"], "enforced": bool(r["enforced"])}
        fin = {"decision": r["final_decision"], "by": r["final_by"], "reason": r["final_reason"], "mult": r["size_mult"]}
        return _agent_item(r, v, cons, fin, tag, r["ts"], mk(r["asset_class"]), signal_id=r["signal_id"])
    # newest first, trades before no-trades, high consensus first within the day
    top = sorted(stored, key=lambda r: (r["final_decision"] != "TRADE", -(r["consensus_score"] or 0)))
    for r in top[:5]:
        seen.add(r["signal_id"])
        out["items"].append(from_store(r, "traded" if r["final_decision"] == "TRADE" else "candidate"))

    def replay(sig, tag, risk: Verdict, final_override=None, **extra):
        v = TM.run_analysts(TM.features(sig, db, settings, now))
        cons = combine(v, a.enforce, a.block_below, a.downsize_below, a.downsize_mult)
        fin = final_override or final_call(cons, risk if cons.blocked_by is None else None)
        return _agent_item(sig, {**{k: x.as_dict() for k, x in v.items()}, "risk": risk.as_dict()}, cons.as_dict(),
                           fin, tag, sig["ts"], mk(sig["asset_class"]), preview=True, **extra)
    # live / last trade
    pos = _rows(db, "SELECT p.*, s.evidence_json, s.validation_status AS vs FROM positions p JOIN signals s ON s.id = "
                    "p.signal_id ORDER BY (p.status='open') DESC, COALESCE(p.closed_ts, p.opened_ts) DESC LIMIT 1")
    if pos:
        p0 = pos[0]
        rv = db.conn.execute("SELECT * FROM agent_reviews WHERE signal_id=?", (p0["signal_id"],)).fetchone()
        tag = "live trade" if p0["status"] == "open" else "last trade"
        if rv:
            out["trade"] = from_store(dict(rv), tag)
        else:                        # opened before the team existed: re-score it now, say so
            sig = {"id": p0["signal_id"], "symbol": p0["symbol"], "asset_class": p0["asset_class"], "strategy": p0["strategy"],
                   "evidence_json": p0["evidence_json"], "validation_status": p0["vs"], "ts": p0["opened_ts"]}
            sig = _Row(sig)
            risk = Verdict("risk", 100, "APPROVE", "It passed the Risk Engine's checks when it was opened.", data={})
            out["trade"] = replay(sig, tag, risk, {"decision": "TRADE", "by": "risk", "reason": risk.reason, "mult": 1.0},
                                  note="Opened before the analyst team existed; the analysts are re-scoring it now.")
        out["trade"]["pnl"] = p0.get("unrealized_pnl_usd") if p0["status"] == "open" else p0.get("realized_pnl_usd")
        seen.add(p0["signal_id"])
    # best near-misses (rejected before reaching the Risk Engine)
    near = _rows(db, "SELECT s.*, sc.total_score FROM signals s LEFT JOIN signal_scores sc ON sc.signal_id = s.id "
                     "WHERE s.status = 'rejected' AND s.ts >= ? AND s.evidence_json IS NOT NULL "
                     "ORDER BY sc.total_score DESC LIMIT 40", (day_ago,))
    taken = {i["symbol"] for i in out["items"]}
    for sg in near:
        if len([i for i in out["items"] if i["tag"] == "near miss"]) >= 3:
            break
        if sg["id"] in seen or sg["symbol"] in taken:
            continue
        taken.add(sg["symbol"])
        why = (ctx.why(sg["reject_reason"], sg["asset_class"]) if ctx else sg["reject_reason"]) or "Stopped early."
        risk = TM.not_reached(f"Not asked: the scanner stopped it first ({why})")
        out["items"].append(replay(_Row(sg), "near miss", risk,
                                   {"decision": "NO_TRADE", "by": "scanner", "reason": why, "mult": 0.0}))
    return out


class _Row(dict):
    """dict that also answers .keys() like sqlite3.Row (for TM.features on re-scored rows)."""


def llm_view(settings: Settings, regs: dict) -> dict:
    b = regs.get("llm_budget") or {}
    return {"enabled": settings.llm.enabled, "spent_s": b.get("spent"), "budget_s": settings.llm.budget_s,
            "calls": b.get("calls"), "fallbacks": b.get("fallbacks")}


def regime_view(settings: Settings, regs: dict) -> list[dict]:
    """D100: current market regime per asset class + which strategies may trade in it (plain English)."""
    rc = settings.regime
    out = []
    for ac, label in (("stock", "Stocks"), ("crypto", "Crypto")):
        r = regs.get(f"regime_{ac}")
        if not rc.enabled or not r:
            out.append({"market": label, "text": "Not measured yet", "allowed": "", "tone": "neutral"})
            continue
        cell = f"{r['trend']}/{r['vol']}"
        on = [strategy(n) for n, cells in (rc.matrix.get(ac) or {}).items() if cell in cells]
        if ac == "stock" and rc.stock_watch_only:
            allowed = "Watch only: stock signals are logged, no stock trades."
        else:
            allowed = ("Allowed now: " + ", ".join(on)) if on else "No strategy is allowed in this market, so no new trades."
        out.append({"market": label, "benchmark": r.get("benchmark"), "trend": r["trend"], "vol": r["vol"],
                    "text": r.get("text"), "as_of": r.get("as_of"), "allowed": allowed,
                    "tone": {"bull": "good", "bear": "bad"}.get(r["trend"], "neutral")})
    return out



_WD = ("po", "út", "st", "čt", "pá", "so", "ne")


def fee_test_label(until: datetime) -> str:
    from zoneinfo import ZoneInfo
    local = until.astimezone(ZoneInfo("Europe/Prague"))
    return (f"Test bez poplatků a skluzu do {_WD[local.weekday()]} {local.day}.{local.month} {local.strftime('%H:%M')}")


def fee_test_view(settings: Settings, db, now: datetime) -> dict | None:
    """Home-tab note for the D109/D110 fee+slippage-off window. Hidden before/after the window."""
    fees = settings.fees
    if not fees.disabled_until:
        return None
    if not (settings.fees_off(now) or settings.slippage_off(now)):
        return None
    ideal = with_slip = with_both = 0.0
    n = 0
    cols = {r[1] for r in db.conn.execute("PRAGMA table_info(positions)")}
    if "fees_waived" in cols or "slippage_waived" in cols:
        has_gslip = "gross_slippage_usd" in cols
        has_sw = "slippage_waived" in cols
        sel = ("SELECT status, quantity, entry_price, exit_price, mark_price, fees_usd, "
               "slippage_usd, realized_pnl_usd, COALESCE(gross_fees_usd, fees_usd) AS gross_fees, "
               "fees_waived")
        if has_gslip:
            sel += ", COALESCE(gross_slippage_usd, slippage_usd, 0) AS gross_slip"
        else:
            sel += ", COALESCE(slippage_usd, 0) AS gross_slip"
        if has_sw:
            sel += ", slippage_waived"
        where = " WHERE fees_waived=1" + (" OR slippage_waived=1" if has_sw else "")
        for r in _rows(db, sel + " FROM positions" + where):
            qty = r["quantity"] or 0.0
            entry = r["entry_price"] or 0.0
            fees_ch = r["fees_usd"] or 0.0
            if r["status"] == "closed":
                px = r["exit_price"] or entry
                # Window fills are at mid, so price move is the ideal (no fees, no slippage).
                # Charged fees (if any, e.g. an exit after the deadline) are added back.
                actual = r["realized_pnl_usd"] if r["realized_pnl_usd"] is not None else ((px - entry) * qty - fees_ch)
            else:
                px = r["mark_price"] or entry
                actual = (px - entry) * qty - fees_ch
            move = (px - entry) * qty
            gross_fees = r["gross_fees"] if r["gross_fees"] is not None else fees_ch
            gross_slip = r["gross_slip"] if r["gross_slip"] is not None else 0.0
            # Ideal = mid-to-mid (price move). realized already subtracts only charged fees.
            pnl_ideal = move
            ideal += pnl_ideal
            with_slip += pnl_ideal - gross_slip
            with_both += pnl_ideal - gross_slip - gross_fees
            n += 1
    return {
        "active": True,
        "from": fees.disabled_from.isoformat() if fees.disabled_from else None,
        "until": fees.disabled_until.isoformat(),
        "label": fee_test_label(fees.disabled_until),
        "pnl_ideal": round(ideal, 2),
        "pnl_with_slippage": round(with_slip, 2),
        "pnl_with_slippage_and_fees": round(with_both, 2),
        "pnl_without_fees": round(ideal, 2),          # alias kept for older snapshots
        "pnl_with_fees": round(with_both, 2),
        "n_trades": n,
    }


def build_view(settings: Settings, db_path=None, now: datetime | None = None, live_prices: bool = False) -> dict:
    now = now or datetime.now(timezone.utc)
    ctx = _Ctx(settings)
    d = collect(settings, db_path, now=now, live_prices=live_prices)
    db = ReadOnlyDB(db_path or settings.db_path)
    day_ago = (now - timedelta(hours=24)).isoformat()
    fee_test = None
    try:
        runs = _rows(db, "SELECT id, started_ts, finished_ts, scanner, summary_json FROM scan_runs "
                         "WHERE mode='live' AND started_ts >= ? ORDER BY id DESC LIMIT 400", (day_ago,))
        closed = _rows(db, "SELECT symbol, asset_class, strategy, direction, entry_price, exit_price, realized_pnl_usd, "
                           "r_multiple, exit_reason, opened_ts, closed_ts, leverage, initial_stop, initial_target "
                           "FROM positions WHERE status='closed' ORDER BY closed_ts DESC LIMIT 25")
        executed = _rows(db, "SELECT ts, symbol, strategy, scan_run_id, entry_price, stop_loss, take_profit FROM signals "
                             "WHERE status='executed' ORDER BY id DESC LIMIT 50")
        eq = db.conn.execute("SELECT ts, equity_usd FROM equity_snapshots ORDER BY id").fetchall()
        learning = learning_view(db)
        size_notes = {}
        for r in _rows(db, "SELECT p.symbol, p.signal_id, e.details_json FROM positions p "
                         "JOIN risk_evaluations e ON e.signal_id = p.signal_id WHERE e.approved = 1"):
            n = (json.loads(r["details_json"] or "{}") or {}).get("note")
            if n:
                size_notes[r["symbol"]] = n
        agents = agents_view(db, settings, now, ctx)
        whys = {r["symbol"]: json.loads(r["evidence_json"] or "{}").get("why") for r in _rows(
            db, "SELECT p.symbol, s.evidence_json FROM positions p JOIN signals s ON s.id = p.signal_id "
                "WHERE p.status = 'open'", ())}
        regs = {k: json.loads(v) for k, v in db.conn.execute(
            "SELECT key, value_json FROM system_state WHERE key IN ('regime_stock', 'regime_crypto', "
            "'llm_news_summary', 'llm_verdicts', 'llm_budget')").fetchall()}
        fee_test = fee_test_view(settings, db, now)
    finally:
        db.close()
    executed_by_run: dict = {}
    for e in executed:
        executed_by_run.setdefault(e["scan_run_id"], []).append(
            {"symbol": e["symbol"], "strategy": strategy(e["strategy"]), "entry": e["entry_price"],
             "sl": e["stop_loss"], "tp": e["take_profit"], "ts": e["ts"]})

    live = _live_keys(d.get("shadow"))

    # newest result per symbol over the last 24 h
    latest: dict[str, dict] = {}
    scanned_24h: dict[str, set] = {"stock": set(), "crypto": set()}
    for r in runs:
        for s in json.loads(r["summary_json"] or "{}").get("symbols", []):
            scanned_24h.setdefault(r["scanner"], set()).add(s.get("symbol"))
            if s.get("symbol") not in latest:
                latest[s.get("symbol")] = _symbol_result(s, r["scanner"], ctx, live) | {"ts": _ts(r)}
    order = {"Signal": 0, "Shadow": 1, "Rejected": 2, "No setup": 3, "Skipped": 4}
    results = sorted(latest.values(), key=lambda x: (order.get(x["result"], 9), -(x["rr"] or -9), x["symbol"] or ""))
    near = [x for x in results if x["result"] in ("Rejected", "Signal", "Shadow")]
    near.sort(key=lambda x: (x["result"] != "Signal", -(x["rr"] if x["rr"] is not None else -9)))
    best_near = next((x for x in near if x["result"] == "Rejected"), None)

    cycles = _cycles(runs, executed_by_run, ctx, live)
    o = d["overview"]
    last_scan = max((_ts(r) for r in runs), default=None)
    try:
        age_min = (now - datetime.fromisoformat(last_scan)).total_seconds() / 60 if last_scan else None
    except ValueError:
        age_min = None
    halted = o["safe_state"]["halted"]
    status = "paused" if halted else ("running" if age_min is not None and age_min <= 20 else "not running")
    from app.data.calendar import regular_session_open
    wl_s, wl_c = settings.markets.stocks.watchlist, settings.markets.crypto.watchlist

    step = max(1, len(eq) // 400)
    equity = [[t, round(v, 2)] for t, v in eq[::step]] + ([[now.isoformat(), o["equity"]]] if eq else [])

    def _pos_notes(p):
        notes = []
        entry, sl = p.get("entry_price"), p.get("stop_loss")
        if entry and sl and sl >= entry:
            notes.append("Stop moved to entry")
        adjs = p.get("adjustments") or []
        if any((a.get("rule") == "breakeven") for a in adjs) and "Stop moved to entry" not in notes:
            notes.append("Stop moved to entry")
        if any((a.get("rule") == "partial_tp") for a in adjs) or (p.get("partial_qty") or 0) > 0:
            notes.append("Took 50% at +1R")
        return " · ".join(notes)

    positions = [{
        "symbol": p["symbol"], "market": "Crypto" if p["asset_class"] == "crypto" else "Stock", "side": "Long",
        "strategy": strategy(p["strategy"]), "entry": p["entry_price"], "now": p.get("current_price"),
        "sl": p["stop_loss"], "tp": p["take_profit"], "pnl": p.get("unrealized_pnl_usd"), "leverage": p.get("leverage") or 1,
        "opened_ts": p["opened_ts"], "tv": tv_symbol(p["symbol"], p["asset_class"]),
        "why": whys.get(p["symbol"]),
        "size_note": size_notes.get(p["symbol"]),
        "mgmt_note": _pos_notes(p),
        "overnight": p["strategy"] == settings.swing.strategy} for p in d.get("portfolio", [])]
    trades = [{
        "symbol": c["symbol"], "market": "Crypto" if c["asset_class"] == "crypto" else "Stock", "side": "Long",
        "strategy": strategy(c["strategy"]), "entry": c["entry_price"], "exit": c["exit_price"],
        "sl": c.get("initial_stop"), "tp": c.get("initial_target"), "pnl": c["realized_pnl_usd"],
        "r": c["r_multiple"], "result": exit_reason(c["exit_reason"]),
        "tone": "good" if (c["realized_pnl_usd"] or 0) >= 0 else "bad", "opened_ts": c["opened_ts"],
        "closed_ts": c["closed_ts"], "size_note": size_notes.get(c["symbol"])} for c in closed]

    # pipeline: each step = what it does + latest items
    news = d.get("news") or []
    rejected_items = [x for cyc in cycles for x in cyc["rejected"]]
    closed24 = [t for t in trades if (t["closed_ts"] or "") >= day_ago]
    entries24 = [e for e in executed if (e["ts"] or "") >= day_ago]

    def news_item(n):
        label, tone = sentiment(n.get("sentiment"))
        sc = n.get("sentiment")
        return {"ts": n.get("published_ts") or n.get("fetched_ts"), "tone": tone,
                "text": f"{label.capitalize()}" + (f" ({sc:+.2f})" if sc is not None else "") + f": {n.get('title')}"}
    last_c = cycles[0] if cycles else None
    summ = regs.get("llm_news_summary")
    verdicts = [v for v in reversed(regs.get("llm_verdicts") or []) if (v.get("ts") or "") >= day_ago]
    ai_items = [{"ts": v["ts"], "tone": "bad" if v["decision"] == "VETO" else "good",
                 "text": (f"AI check blocked {v['symbol']}: {v['reason']}" if v["decision"] == "VETO"
                          else f"AI check approved {v['symbol']}: {v['reason']}")} for v in verdicts[:5]]
    pipeline = [
        {"key": "scan", "icon": "scan", "label": "Scan", "count": sum(c["pairs"] for c in cycles),
         "desc": "Every ~30 seconds the bot checks the next batch of stocks and crypto for a trade setup.",
         "latest": f"Last: {last_c['what']} checked" if last_c else "No scans yet",
         "items": [{"ts": c["ts"], "tone": "neutral",
                    "text": f"Checked {c['what']}: " + ", ".join(c["symbols"][:8])
                            + (f" and {len(c['symbols']) - 8} more" if len(c["symbols"]) > 8 else "")} for c in cycles]},
        {"key": "filter", "icon": "filter", "label": "Filter", "count": len(rejected_items),
         "desc": ("Ideas that look good are still checked for profit versus risk, spread and depth limits, and trading volume. Fees and slippage are off for this test. Weak ones are dropped."
                  if settings.fees_off(now) and settings.slippage_off(now) else
                  "Ideas that look good are still checked for profit after fees, risk and trading volume. Weak ones are dropped."),
         "latest": (f"Last dropped: {rejected_items[0]['symbol']}") if rejected_items else "Nothing dropped recently",
         "items": [{"ts": x["ts"], "tone": "bad", "text": f"{x['symbol']} ({x.get('strategy')}): {x['why']}"}
                   for x in rejected_items[:10]]},
        {"key": "analyst", "icon": "brain", "label": "News analyst (FinBERT)", "count": len(news),
         "desc": "Reads market headlines and rates each one positive, negative or neutral. Good news can support a trade; bad news can block one.",
         "latest": (f"Last: {sentiment(news[0].get('sentiment'))[0]} headline") if news else "No headlines yet",
         "items": ([{"ts": summ["ts"], "tone": "neutral", "text": "AI news summary: " + summ["text"].replace("\n", " ")}]
                   if summ else []) + [news_item(n) for n in news[:10]]},
        {"key": "entry", "icon": "entry", "label": "Entry", "count": len(entries24),
         "desc": "When an idea passes every check, the bot opens a simulated (paper) trade with a stop-loss and a take-profit.",
         "latest": (f"Last: bought {entries24[0]['symbol']}") if entries24 else "No new trades in 24 h",
         "items": ai_items + ([{"ts": e["ts"], "tone": "good",
                     "text": f"Bought {e['symbol']} ({strategy(e['strategy'])}) at {e['entry_price']:,.4g}, "
                             f"stop-loss {e['stop_loss']:,.4g}, take-profit {e['take_profit']:,.4g}"} for e in entries24[:10]]
                   or [{"ts": best_near["ts"] if best_near else None, "tone": "neutral",
                        "text": "No trade opened in the last 24 h. "
                                + (f"Closest call: {best_near['symbol']}. {best_near['why']}" if best_near
                                   else "No idea came close.")}])},
        {"key": "guard", "icon": "guard", "label": "Guard (stop-loss / take-profit)", "count": len(closed24),
         "desc": "Watches open trades and closes them when the price hits the stop-loss (limit the loss) or the take-profit (lock in gain).",
         "latest": (f"Last: {closed24[0]['symbol']} {closed24[0]['result'].lower()}") if closed24 else "No exits in 24 h",
         "items": [{"ts": t["closed_ts"], "tone": t["tone"],
                    "text": f"{t['symbol']}: {t['result'].lower()}, {'+' if (t['pnl'] or 0) >= 0 else '-'}${abs(t['pnl'] or 0):,.2f}"}
                   for t in trades[:10]]},
    ]

    events = [{"ts": c["ts"], "kind": "scan", "text": f"Checked {c['what']}, {c['signals']} ideas, {c['entries']} trades"}
              for c in cycles]
    events += [{"ts": x["ts"], "kind": "filter", "text": f"Dropped {x['symbol']}: {x['why']}"} for x in rejected_items[:15]]
    events += [{"ts": e["ts"], "kind": "entry", "text": f"Bought {e['symbol']} ({strategy(e['strategy'])})"} for e in entries24[:10]]
    events += [{"ts": t["closed_ts"], "kind": "guard" if t["tone"] == "good" else "loss",
                "text": f"Closed {t['symbol']}: {t['result'].lower()}, {'+' if (t['pnl'] or 0) >= 0 else '-'}${abs(t['pnl'] or 0):,.2f}"}
               for t in trades[:10]]
    events = sorted(events, key=lambda e: e["ts"] or "", reverse=True)[:40]

    # live trade charts: open positions, else the last closed trade
    charts = []
    for p in d.get("portfolio", []) or []:
        mark = p.get("current_price") or p["entry_price"]
        charts.append({"symbol": p["symbol"], "asset_class": p["asset_class"], "open": True, "strategy": strategy(p["strategy"]),
                       "entry": p["entry_price"], "sl": p["stop_loss"], "tp": p["take_profit"], "qty": p["quantity"],
                       "leverage": p.get("leverage") or 1, "pnl": p.get("unrealized_pnl_usd"), "opened_ts": p["opened_ts"],
                       "mark": p.get("current_price"),
                       "pnl_offset": (p.get("unrealized_pnl_usd") or 0) - (mark - p["entry_price"]) * p["quantity"],
                       "candles": [[c[0], c[1], c[2], c[3], c[4]] for c in p.get("candles", [])]})
    if not charts and closed:
        c = closed[0]
        cand = []
        if live_prices and c["asset_class"] != "crypto":
            from app.dashboard.charts import fetch_candles
            cand = [[x[0], x[1], x[2], x[3], x[4]] for x in fetch_candles(c["symbol"], c["asset_class"])[0]]
        charts.append({"symbol": c["symbol"], "asset_class": c["asset_class"], "open": False, "strategy": strategy(c["strategy"]),
                       "entry": c["entry_price"], "exit": c["exit_price"], "sl": c.get("initial_stop"), "tp": c.get("initial_target"),
                       "pnl": c["realized_pnl_usd"], "closed_ts": c["closed_ts"], "exit_reason": exit_reason(c["exit_reason"]),
                       "opened_ts": c["opened_ts"], "candles": cand})

    traded = []
    for x in positions + trades:
        if x["symbol"] not in traded:
            traded.append(x["symbol"])
    tv = ([{"label": s, "tv": tv_symbol(s, "crypto" if s.endswith("-USD") else "stock"), "group": "Traded"} for s in traded]
          + [{"label": s, "tv": tv_symbol(s, "crypto"), "group": "Crypto"} for s in wl_c if s not in traded]
          + [{"label": s, "tv": tv_symbol(s, "stock"), "group": "Stocks"} for s in wl_s if s not in traded])
    errors = [{"ts": e["ts"], "where": (e.get("module") or "").split(".")[0], "text": (e.get("message") or "")[:160]}
              for e in d["system"].get("recent_errors", [])[:5]]
    return {
        "generated_ts": now.isoformat(),
        "summary": {"equity": o["equity"], "start_equity": d["start_equity"], "total_pnl": o["total_pnl"],
                    "daily_pnl": o["daily_pnl"], "open_positions": o["open_positions"],
                    "max_open_positions": o["max_open_positions"], "last_scan": last_scan, "status": status,
                    "status_detail": o["safe_state"]["reason"] if halted else "", "halted": halted,
                    "us_market_open": regular_session_open(now), "mode": o["mode"]},
        "pipeline": pipeline, "events": events, "trade_charts": charts, "cycles": cycles,
        "positions": positions, "trades": trades, "near_misses": near[:15], "best_near": best_near,
        "scan_results": results,
        "universe": {"stocks": len(wl_s), "crypto": len(wl_c),
                     "scanned_24h_stocks": len(scanned_24h.get("stock", ())),
                     "scanned_24h_crypto": len(scanned_24h.get("crypto", ())), "scans_24h": len(runs)},
        "equity_curve": equity, "tv_symbols": tv, "errors": errors,
        "regime": regime_view(settings, regs),
        "news_summary": None if not summ else {"ts": summ["ts"], "points": summ["text"].split("\n"),
                                               "model": summ.get("model")},
        "llm": llm_view(settings, regs),
        "learning": learning,
        "agents": agents,
        "fee_test": fee_test,
        "strategies": strategy_view(d),
    }
