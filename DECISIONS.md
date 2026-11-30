# Decisions log

Reversible technical decisions made during development. Newest last.

| # | Date | Decision | Why | How to reverse |
|---|---|---|---|---|
| D1 | 2026-11-24 | Project at `/workspace/atlas-trading-ai/` (persistent box storage, not inside dist/build/out) | Those folder names may be wiped on box refresh | move folder |
| D2 | 2026-11-24 | Python 3.13.5 in a local `.venv` managed by `uv`, pinned `requirements.txt` | Reproducible, fast installs | delete `.venv`, re-run setup |
| D3 | 2026-11-24 | Minimal deps for M1: pydantic, pyyaml, requests, pandas, numpy, pytest. FastAPI/Streamlit deferred to M7 | Spec: "start simple"; box RAM is shared and tight | add when needed |
| D4 | 2026-11-24 | Settings in `config/default.yaml`, validated by frozen pydantic models with `extra="forbid"` | Typos and unsafe values fail at startup instead of silently | edit YAML / overlay via `ATLAS_CONFIG` |
| D5 | 2026-11-24 | Safety invariants are type-level: `mode: Literal["paper"]`, `leverage_enabled: Literal[False]`, `require_stop_loss: Literal[True]`, etc. | An unsafe config cannot even be loaded | intentionally not reversible without code change |
| D6 | 2026-11-24 | Config hash recorded at every start; changes stored in `config_snapshots` + `config_changed` event | "Never silently modify trading parameters" | — |
| D7 | 2026-11-24 | Secrets only from env vars / git-ignored `.env`, held as `SecretStr`; log redaction filter masks known secrets and token patterns | Never expose keys | — |
| D8 | 2026-11-24 | SQLite (WAL, `synchronous=FULL`, foreign keys on) with ordered SQL migrations | Spec default; single-process app | migrate to Postgres later if justified |
| D9 | 2026-11-24 | Audit tables are append-only via DELETE-blocking triggers; fills immutable; `order_requests.execution_mode CHECK = 'paper'`; `client_order_id UNIQUE` as idempotency key | Auditability, no duplicate orders, no deleted losers | new migration |
| D10 | 2026-11-24 | Money stored as REAL (float64) for now | Simulation at $1,000 scale; cents-level float error negligible | migrate to integer cents if needed |
| D11 | 2026-11-24 | SAFE STATE flag persisted in `system_state`; set on DB integrity failure or manual `halt`; cleared only by explicit `resume` (journaled) | Spec section 15 | — |
| D12 | 2026-11-24 | A database file that is not SQLite at all makes startup fail loudly (exception) rather than enter safe state, because the state cannot be stored in a broken DB | Fail closed | — |
| D13 | 2026-11-24 | (updated M5, see D53/D56) Execution provider default = `internal_sim` (own simulator). Alpaca paper integration prepared but needs a free account + keys (not created) | No sign-ups without the user; simulator needs nothing | set keys in `.env`, `provider: alpaca_paper` |
| D14 | 2026-11-24 | Stock data: Yahoo chart endpoint (free, unofficial, no key). Treated as `delayed` unless timestamps prove freshness | Only reliable keyless US-equity intraday source reachable; Stooq returned 404 | swap provider in M2 |
| D15 | 2026-11-24 | Crypto data: Coinbase Exchange + Kraken + Binance public mirror (`data-api.binance.vision`); CoinGecko for fundamentals | All keyless and reachable; multiple sources allow cross-validation | — |
| D16 | 2026-11-24 | X/social engine disabled (`needs_credentials`); not claiming X monitoring | Spec: "Do not claim to monitor X unless a working API is configured"; X search needs a paid tier | add `X_BEARER_TOKEN` |
| D17 | 2026-11-24 | Crypto fee assumption 60 bps taker, slippage 10 bps crypto / 5 bps stocks, $0 stock commission | Conservative retail assumptions; configurable | edit YAML |
| D18 | 2026-11-24 | Live-network tests marked `@pytest.mark.live`; offline suite has no network | Deterministic CI + real verification | — |
| D19 | 2026-11-24 | Times stored in UTC ISO-8601; user zone Europe/Prague, market zone America/New_York in config | Unambiguous audit trail | — |
| D20 | 2026-11-24 | One normalized `Candle`/`Quote` model (UTC open time, OHLCV, `is_complete`, stock `session`) for all providers; canonical symbols `AAPL` / `BTC-USD` | Strategies never see provider-specific formats | — |
| D21 | 2026-11-24 | Freshness: `live` if the last complete bar closed ≤ 2 bars + 60 s ago; otherwise `delayed`; `stale` if > 5 bars while market open; closed stock market → `delayed`, not stale; DB fallback → `cached`; nothing → `unavailable`. Only live + non-stale + valid = tradable | Spec: distinguish live/delayed/cached/unavailable | edit `data.*` in YAML |
| D22 | 2026-11-24 | Forming (incomplete) bars are stored but flagged and excluded from `complete`/`last_complete`; finalized bars are never rewritten in the DB (upsert only updates rows still marked incomplete) | No signals on incomplete candles; reproducible history | — |
| D23 | 2026-11-24 | Cross-check = median consensus; crypto tolerance 50 bps (Binance is USDT-quoted, basis ~10-15 bps observed), stocks 100 bps; outliers excluded when a majority agrees; no majority → divergent | Multiple free crypto sources; stocks have only one keyless source | edit YAML |
| D24 | 2026-11-24 | SAFE STATE triggers: malformed payload, OHLC/timestamp violations, crossed book, cross-source divergence, all sources failing, unexpected engine exception. Not triggers: one source down with a working fallback, unknown ticker (404), stale/closed market (just not tradable) | Spec §15 fail-closed without halting on routine single-source blips | edit `app/data/engine.py` |
| D25 | 2026-11-24 | NYSE holidays/early closes hard-coded for 2025-2027; any other year raises `CalendarUnknown` (fail closed) | No free keyless calendar API needed; must be updated yearly | add years in `app/data/calendar.py` |
| D26 | 2026-11-24 | Yahoo hourly bars are session-anchored (09:30 ET) and some are 30 min long; stock 1h bars use a 30-min alignment grid and are complete once a later on-grid bar exists | Matches what Yahoo really returns (verified live) | — |
| D27 | 2026-11-24 | Yahoo prices rounded to 6 decimals (strip float32 artefacts); pre/post-market bars included and labelled by session | Spec: premarket/after-hours where supported | `include_prepost: false` |
| D28 | 2026-11-24 | Provider HTTP: 10 s timeout, 2 retries with exponential backoff on 429/5xx/network, polite min interval (0.2 s, Yahoo 0.5 s); 400/404 → `SymbolNotSupported` | Rate-limit friendly, no hammering free APIs | — |
| D29 | 2026-11-24 | `ATLAS_CONTACT_EMAIL` = the bot's own inbox address, stored only in git-ignored `.env` (chmod 600) | SEC fair-access User-Agent; nothing is sent from it | edit `.env` |
| D30 | 2026-11-24 | Alpaca wired as 2nd stock source via read-only `data.alpaca.markets` (free IEX feed) only when `ALPACA_*` env vars exist; probe uses paper `/v2/account`; no order endpoints in code yet | Second source for cross-checks + bid/ask; IEX volume is a fraction of consolidated volume, so Yahoo stays primary | remove from `data.stock_sources` |
| D31 | 2026-11-24 | **Trading-cost assumption changed**: crypto fee 60 → 10 bps/side (Binance spot base-tier taker, EU-available); slippage unchanged (10 bps crypto, 5 bps stocks). Logged as config change | At 60 bps no intraday crypto setup can reach R:R 2 after costs; 10 bps matches a real low-cost venue. Kubiqq may override | `execution.crypto_fee_bps` |
| D32 | 2026-11-24 | Scanner timeframes: stocks 5m (regular-session bars only, pre-market as context), crypto 15m | 5m crypto moves are smaller than round-trip costs | `scanner.*_timeframe` |
| D33 | 2026-11-24 | Indicators: classic definitions (SMA-seeded EMA, Wilder RSI/ATR, population-std Bollinger, session-anchored VWAP: stocks per ET day regular session, crypto per UTC day). RVOL for stocks = time-of-day RVOL (same slot on prior days) | Matches published references (Wilder RSI example within rounding) | — |
| D34 | 2026-11-24 | Strategies are long-only (no shorting configured), evaluate only the last COMPLETE bar, and target = 2.5 R capped by the first tested resistance (≥ 2 touches) in the way | Transparent, comparable across strategies; all params are unvalidated hypotheses until M6 | `scanner.*_strategies.*.params` |
| D35 | 2026-11-24 | Net R:R = (reward − round-trip cost) / (risk + round-trip cost); signals with net R:R < 2, stops < 0.25 ATR or > 3 ATR, or failing liquidity filters are journaled as `rejected` | Spec §6: costs must be included; rejected signals are never silently dropped | — |
| D36 | 2026-11-24 | (updated M4: news + sentiment now live, max 85 until M6) Score = Σ weight × component; news, sentiment and quant components are `None` until M4/M6 → signals are `incomplete`, max score 55 (< 60) so nothing is tradable yet; `score_on_available` and `confidence` shown for ranking | Spec §5: missing essential data → incomplete | — |
| D37 | 2026-11-24 | ~~News-driven momentum disabled until M4~~ (superseded by D49) News-driven momentum (stocks) registered but disabled until the news engine (M4) exists | Spec: never fabricate catalysts | enable in config after M4 |
| D38 | 2026-11-24 | Order-book strategies (imbalance, liquidity change) use public L2 snapshots (Coinbase/Kraken/Binance), stored in `orderbook_snapshots`; liquidity change needs ≥ 5 stored snapshots; both-sides depth collapse is a risk alert, not a long signal | Crypto-specific microstructure, spoofing caveat recorded in evidence | — |
| D39 | 2026-11-24 | `scan --research` runs on delayed data but persists no signals (scan_runs row only) | Lets us inspect strategies while the US market is closed without polluting the journal | — |
| D40 | 2026-11-24 | Signal idempotency via `signal_key = symbol|strategy|timeframe|bar` (UNIQUE) | Prevent duplicate signals on re-scans | — |
| D41 | 2026-11-24 | Quotes with spread > 200 bps (e.g. IEX after hours) are stored but excluded from price consensus | Wide stale quotes would distort cross-checks | `data.max_quote_spread_bps` |
| D42 | 2026-11-24 | News sources = free keyless RSS/Atom + SEC EDGAR JSON, tiered: 1 primary (SEC, Fed, BLS, FDA, CFTC, exchange status pages), 2 wire/major media (Yahoo headlines, MarketWatch, PR Newswire), 3 crypto media (CoinDesk, Cointelegraph, Decrypt), 4 social (X). Tier confidence 0.95 / 0.70 / 0.60 / 0.30. CNBC & GlobeNewswire RSS (403) and the Nasdaq earnings API (timeout) were unreachable and are not used; Finnhub/NewsAPI need sign-ups (not done) | Spec: free sources only, source + confidence on every item | `app/intelligence/sources.py` |
| D43 | 2026-11-24 | Analysis is deterministic rules, not an ML model: ~45 regex catalyst rules + SEC 8-K item map + finance lexicon (3-token negation). Item sentiment = 0.6 × catalyst direction + 0.4 × lexicon; status-page items use rules only. A negated catalyst ("kills rate-hike bets") gets direction 0 — never flipped | Transparent, testable, auditable; no paid NLP APIs. Known limit: headline-level understanding only | `catalysts.py`, `sentiment_lexicon.py` |
| D44 | 2026-11-24 | Ticker tagging: cashtag 1.0, upper-case ticker 0.9 (ambiguous tickers like META/AMD/SOL need a cashtag or name), company/coin name 0.85; a mention only in the summary counts ×0.5 and context uses tags ≥ 0.6, so peer/partner name-drops are not attributed to the symbol | Observed live: Yahoo summaries name-drop Nvidia in unrelated stories | `news.min_tag_confidence` |
| D45 | 2026-11-24 | Verification: a story (cluster of items with Jaccard title similarity ≥ 0.45 within 36 h from different sources) is verified if any item is tier 1, or ≥ 2 independent tier ≤ 3 sources carry it; unverified items get ×0.8 weight; social never verifies alone | Spec: source verification; reduce misinformation | `news.story_similarity` |
| D46 | 2026-11-24 | Publication time is never invented: missing time → confidence ×0.6, future time (scheduled maintenance) → 0 and excluded from context, older than 72 h → ×0.5. Context queries are bounded by `now` (no look-ahead in research/replay) | Spec: every signal has a real publication time | `verify.time_quality` |
| D47 | 2026-11-24 | Symbol context = 24 h window, 6 h half-life, weight = confidence × decay × impact (low 0.5 / medium 1 / high 2), one vote per story. News component = 50 + 50 × aggregate × min(1, weight/1.5); no news = 40 (lack of catalyst is mildly negative for momentum); engine unhealthy (no ingest ≤ 60 min or < 50 % sources ok) = None → signal incomplete | Spec §5 news 20 % | `news.*` |
| D48 | 2026-11-24 | Sentiment composite = news 40 / X 15 / price action 25 / volume 10 / macro 10 (weights renormalised over available parts); X is None without a token. Positive social is clipped to 0 when fundamentals are negative or structure bearish; a verified high-impact negative catalyst caps the composite at 0 and vetoes longs (signal rejected). Sentiment component is None while news is unhealthy (price/volume alone are already in technical/momentum) | Spec: social must never override negative fundamentals; identify conflicts | `app/sentiment/aggregate.py` |
| D49 | 2026-11-24 | News-driven momentum enabled: needs a positive catalyst (≥ medium impact, confidence ≥ 0.6, ≤ 16 h old) and confirmation: close > VWAP, bullish bar, new 6-bar high, time-of-day RVOL ≥ 2; stop = 3-bar low − 0.1 ATR; target 2.5 R (capped) | Spec strategy list; parameters are unvalidated hypotheses (M6) | `scanner.stock_strategies.news_momentum` |
| D50 | 2026-11-24 | Ingestion failure policy: a single source failing = warning; ALL sources failing in one run = SAFE STATE (halt new simulated trades) | Spec §15 fail closed, without halting on routine blips | `news.halt_if_all_sources_fail` (locked true) |
| D51 | 2026-11-24 | Analyzer versioning: `ANALYZER_VERSION` is part of the dedupe hash and stored per row; when rules change, items are re-analysed as new rows and context reads only the current version (append-only audit preserved). Dev DB therefore contains v0/v1 rows from development | Rules will keep improving; never rewrite audit rows | `app/intelligence/engine.py` |
| D52 | 2026-11-24 | SEC: watchlist 8-K/10-Q/10-K/S-1/S-3/424B/13D/G and Form 4 from `data.sec.gov/submissions` (7-day lookback, ≤ 5 Form 4 per ticker per run), ≈ 8 req/s, contact e-mail in User-Agent; Form 4 open-market buys ≥ $50k = medium positive, sales = low negative (10b5-1 noted). Insider data only from legally disclosed public filings | Spec: insider analysis from public filings only; SEC fair-access policy | `news.filings_lookback_days`, `news.form4_per_ticker` |
| D53 | 2026-11-24 | ATLAS's own internal ledger ($1,000) is the single source of truth for equity, P&L and limits; execution provider stays `internal_sim` | Spec $1,000 portfolio; the Alpaca paper account has a fixed $100k default balance and cannot be set to $1,000 | — |
| D54 | 2026-11-24 | Position sizing: qty = min(risk budget / per-unit loss at stop incl. entry+exit fees, spread and stop slippage; 50 % of equity; cash) rounded down to lot step (stocks 0.001 fractional, crypto 1e-6); budget = min(0.25 % of CURRENT equity, remaining daily loss budget). Min notional $5 | Spec: risk recalculated from current equity, costs included, no leverage | `risk.*`, `execution.*_qty_step` |
| D55 | 2026-11-24 | Risk rules (all journaled per evaluation in `risk_evaluations` + `risk_checks`): SAFE STATE, paper mode, long-only, signal complete (status new), score ≥ 70, not expired, live data, valid stop < entry < target, reliable + fresh (≤ 90 s) quote, stock regular session and no entries < 15 min before close, max 2 positions, no second position per symbol (no averaging down), no duplicate order per signal, daily loss < 1 % of day-start equity, < 3 consecutive losses today, 60 min symbol cooldown after a loss, no chasing (> 0.25 R drift), price above stop, risk ≤ budget, cash covers notional, net R:R ≥ 2 at the actual expected fill, order ≤ 1 % of average bar dollar volume. Any exception = risk engine failure → SAFE STATE | Spec section 6 mandatory controls; anti revenge trading | `risk.*` |
| D56 | 2026-11-24 | Alpaca paper ORDER mirroring implemented (bracket orders, paper-api.alpaca.markets only, URL guard) but OFF by default (`execution.alpaca_paper_orders_enabled: false`); stocks only; internal ledger stays authoritative. Read-only eligibility verified: NVDA/AAPL/SPY/TSLA (fractionable) and BTC/ETH/SOL tradable on the paper account | Spec §7 prefers Alpaca paper; the user asked to keep paper orders behind a flag defaulting off | set flag true |
| D57 | 2026-11-24 | Fill model: market buy at ask (or last + 2 bps assumed half-spread) + slippage; market sell at bid − slippage; stop = stop-market at min(stop, bar open) − slippage; target = limit, fills only if a bar trades ABOVE it, at max(target, open); stop assumed first when both hit in one bar; no partial fills (orders are tiny vs liquidity, checked ≤ 1 % of bar $ volume) | Conservative, deterministic, documented on every fill | `app/execution/costs.py` |
| D58 | 2026-11-24 | Position management uses 1m bars starting after the entry (incl. the forming bar's range) so stops between cycles are not missed; mark = latest quote. If data for an open position cannot be fetched → SAFE STATE (no new trades) and retry; the position is not auto-closed blindly | Spec §15: unreliable data → stop trading | `execution.manage_timeframe` |
| D59 | 2026-11-24 | Day trading: stocks are flattened 5 min before the regular close (no overnight holding, locked); crypto max hold 24 h | Spec trading style = day trading | `risk.stock_flatten_minutes_before_close`, `risk.crypto_max_hold_hours` |
| D60 | 2026-11-24 | Accounting day = America/New_York date for both asset classes; day-start equity frozen at first sight of the day (stored in system_state + equity snapshot) | One consistent daily-loss boundary aligned with the US session | — |
| D61 | 2026-11-24 | Kill switch = `kill <reason> [--flatten]`: SAFE STATE + optional market close of all paper positions (last mark if no quote, noted on the fill); `resume --by <name>` required to trade again | Spec kill/safe state; human reset | — |
| D62 | 2026-11-24 | Only complete signals reach the risk engine; until M6 adds the quant component, signals are `incomplete`, so no paper trade will happen in live cycles. Execution path verified with a clearly labelled synthetic signal on a temp DB using real BTC quotes/bars | Spec §5: incomplete ≠ tradable; no bypass of risk checks | — |
| D63 | 2026-11-24 | Yahoo fixes found by live tests at the 04:00 ET pre-market open: an off-grid "current" snapshot row inside the forming bar is merged into that bar (was: two incomplete bars → validation failure → SAFE STATE); 1m range widened 1d → 5d so position management always has bars since entry | Real data behaviour; fail-closed had worked, but the cause was a parser gap | `app/data/providers/yahoo.py` |
| D64 | 2026-11-24 | Historical data (free, cached in `var/history`, rebuildable): Coinbase public 15m candles (crypto, 2 years), Alpaca IEX 5m bars with split adjustment via the free data API (stocks, 2 years), Yahoo 5m (60 days, consolidated volume) as a robustness cross-check only. Only complete, OHLC-valid bars are kept | Spec: real data from free sources; IEX volume is partial but internally consistent (RVOL is relative) | `validation.history_days_*` |
| D65 | 2026-11-24 | The backtester replays the LIVE strategy functions, `build_plan` gate, `CostModel` fills and the pure `size_position()` shared with the risk engine, bar by bar on a trailing 400-bar window; entry at the NEXT bar open; stop first when stop and target are hit in one bar; gaps through the stop fill at the open; stock entry window, EOD flatten, 24 h crypto max hold, max 2 positions, one per symbol, daily loss limit, 3 consecutive losses, 60 min cooldown, no chasing, net R:R ≥ 2 at the actual fill | Spec §10: same cost/fill model, realistic execution, no look-ahead (indicator causality is unit-tested and checked on real data) | `app/backtest/engine.py` |
| D66 | 2026-11-24 | Exits are managed on strategy-timeframe bars (5m / 15m), coarser than the live 1m management, so intrabar order is unknown → stop-first (conservative) | Free 1m history for 2 years × 11 symbols is impractical; conservative bias is preferred | — |
| D67 | 2026-11-24 | Validation protocol fixed before results were seen: IS = first 60 %, OOS = last 40 % by time; walk-forward over 6 blocks (expanding train, 5 test folds, best-train-expectancy variant, ≥ 10 train trades else default); sensitivity = loose/strict neighbours (each unambiguous threshold ±20 % in the direction that admits more/fewer setups, ints ±≥1); cost stress = fees+slippage+spread ×1.5 | Spec §10: OOS, walk-forward, sensitivity, avoid overfitting | `validation.*` |
| D68 | 2026-11-24 | Verdict on DEFAULT (live) params only: `validated` needs OOS ≥ 30 trades, PF ≥ 1.3, expectancy > 0, max DD < 5 %, ≥ 60 % positive WF folds (≥ 3 folds with trades), stress PF > 1, neighbours PF > 1; < 30 OOS trades = `insufficient_data`; else `failed`. Walk-forward-selected params are reported but NEVER auto-deployed (`auto_deploy_params` locked false); no parameter was tuned after seeing results | Spec §14 targets; "never present an unvalidated relationship as an edge" | — |
| D69 | 2026-11-24 | Quant score component: failed → 0 + plan problem (signal `rejected`); insufficient data / not backtestable / stale (> 30 d) / live params or cost model changed since validation → None (signal `incomplete`, never executed); validated → 50 % validation strength (OOS PF, WF consistency) + 25 % relative strength vs SPY / BTC-USD (20-bar return in ATR units) + 25 % volatility vs round-trip cost; EV = OOS expectancy R × risk per unit in evidence | Spec §5/§10 quant engine; completeness gating | `app/quant/engine.py` |
| D70 | 2026-11-24 | Not backtestable (no free historical archive): news_momentum (news), orderbook_imbalance and liquidity_change (L2 books). Their quant stays None → incomplete → never executed. The composite score (news, sentiment, live liquidity) cannot be reproduced historically, so the backtest validates strategy rules + plan gate + risk/portfolio rules, not the score threshold | Honest scope; never fake history | — |
| D71 | 2026-11-24 | Diagnostic run with the net R:R gate lowered to 1.0 is reported next to each strategy to show whether ANY edge exists before costs kill it; it is never used for verdicts, scores or trading | Distinguish "too few trades" from "no edge" honestly | `DIAG_MIN_RR` |
| D72 | 2026-11-24 | Known biases recorded: survivorship (watchlist = today's large caps), IEX partial volume, 2-year window (one market regime mix), assumed half-spread (no historical bid/ask) | Spec: prevent/declare survivorship bias | — |
| D73 | 2026-11-24 | NYSE calendar extended to 2024 (holidays + early closes) for the 2-year stock history; Yahoo history grid filter fixed (datetime64[s] resolution made every row look off-grid) | Found while fetching real history | `app/data/calendar.py`, `app/backtest/history.py` |
| D74 | 2026-11-24 | Backtest runs and trades are journaled in append-only, immutable tables `backtest_runs` / `backtest_trades` (migration 0007) with params hash, cost model, config hash and app version | Spec: auditable validation; quant reads the latest run | — |
| D75 | 2026-11-24 | New validation status `forward_test`: strategies that cannot be backtested AND are listed in `validation.forward_test_strategies` (only `news_momentum`) get a neutral quant score (50) and may execute on ATLAS's internal $1,000 paper ledger. The risk engine has an explicit rule `strategy_validated_or_forward_test`; the trader never mirrors forward-test trades to Alpaca, even if the Alpaca flag were turned on (it stays false). Technical strategies that FAILED validation stay rejected | Kubiqq: news-driven decisions; news history can't be backtested from free sources, so evidence must come from a labelled forward test | `validation.forward_test_*` |
| D76 | 2026-11-24 | Every forward-test trade is journaled separately in append-only `forward_test_trades` (entry/exit, P&L, R, exit reason, triggering catalysts); `forwardtest` CLI + dashboard show win rate, PF, expectancy, drawdown; the test is judged after ≥ 30 closed trades (spec §14 asks ≥ 100 for the final acceptance) | Keep forward-test evidence separable from validated trading | `validation.forward_test_target_trades` |
| D77 | 2026-11-24 | Score reweighted to news-driven: news 40 %, sentiment 15 %, quant 15 %, liquidity 10 %, technical 10 %, momentum/volume 10 % (was 25/20/20/10/15/10). news_momentum now requires a VERIFIED positive catalyst (primary source or ≥ 2 independent sources); technicals only confirm the entry (close > VWAP, bullish bar, new 6-bar high, RVOL ≥ 2). Weights remain hypotheses | Kubiqq's decision after M6 showed no technical edge | `scoring.weights`, `news_momentum.params.require_verified` |
| D78 | 2026-11-24 | Session-aware catalyst freshness (stocks): a positive catalyst is fresh within 16 h OR until the close of the first regular session ending after its publication (after-close earnings / 8-Ks stay eligible at the next open, incl. Friday → Monday), hard cap 96 h, never in the future. Crypto keeps the flat 16 h window | A flat 16 h window expired after-close news before the next open | `news.catalyst_session_aware`, `news.catalyst_max_hours` |
| D79 | 2026-11-24 | M5 risk limits unchanged and test-pinned: $2.50 risk/trade, $10 daily stop, 2 positions, no leverage, net R:R ≥ 2 after costs | Kubiqq | — |
| D80 | 2026-11-24 | Dashboard = Python stdlib `ThreadingHTTPServer` with server-rendered HTML (auto-refresh 30 s) + `/api/state` JSON, no new dependencies. It is READ-ONLY (SQLite `mode=ro`, day-start equity kept in an in-memory overlay), has no trade/kill/send actions, and binds to 127.0.0.1:8765 | Spec §9 suggests Streamlit/FastAPI; stdlib keeps the box lean and the attack surface minimal; monitoring must never change trading state | `dashboard --host --port` |
| D81 | 2026-11-24 | Every panel is labelled: SIMULATED (ledger, portfolio, analytics, forward test, risk decisions) vs REAL (market data, news, integration probes, backtests on real history). Empty states are shown as text, never as placeholder numbers; times shown in Europe/Prague, trading day in New York | Spec §9: clearly distinguish simulated results from real observations | — |
| D82 | 2026-11-24 | Continuous operation = `scripts/run_loop.sh` (one `trade` cycle every 60 s, stop via `var/STOP` or the PID in `var/loop.pid`), started manually with nohup; not started automatically | Kubiqq decides when ATLAS runs unattended | `INTERVAL` env var |
| D95 | 2026-11-25 | Scalp profile overlay `config/scalp.yaml` via `ATLAS_CONFIG` (shorter TF/hold, lower signal gates, tighter lev TP ATR); risk caps and paper-only unchanged | Kubiqq asked to switch the paper loop to scalp style | unset `ATLAS_CONFIG` and restart the loop |
| D96 | 2026-11-25 | Paper scalp: min score 40 (below observed 36-62 / typical 40-50), no resistance cap, max stop 6 ATR, unvalidated strategies may paper-trade; daily-loss / risk-per-trade / max positions / kill switch unchanged | Kubiqq: no auto trade since the loop started; filters too strict; explicitly approved for paper | set paper_trade_unvalidated false / raise min_score, or unset ATLAS_CONFIG |
| D97 | 2026-11-25 | Paper scalp overlay: min_reward_risk 2.0 -> 1.5, lev_min_reward_risk 1.2 -> 1.0 (net of costs). Daily-loss / risk-per-trade / max positions / kill switch unchanged | Kubiqq: every auto signal still failed net R:R (e.g. 0.34 < 1.2, 1.00 < 1.2); explicitly loosened for paper | raise the two values in config/scalp.yaml, or unset ATLAS_CONFIG |
| D98 | 2026-11-26 | Candle 'future' / incomplete-bar checks use a fresh UTC wall clock; a stale cycle-start now after VM sleep or a long cycle no longer false-halts. Genuinely future bars still fail. | After sleep, yesterday's SPY/TSLA (and current BTC) bars were flagged 'timestamp in the future' because `now` was captured at cycle start (~18:45 UTC) and never refreshed | pass `clock=now` in backtests; revert to validating only against the passed `now` |

## D83 - Dashboard v2: simpler top, position charts, equity curve, DEMO rule
- Top of page shows only: balance, today P&L, open positions, risk status, forward-test progress (5 big cards). Everything else (signals, analytics, forward-test trades, validation, news, risk decisions, system/errors) sits in collapsed `<details>`.
- One inline-SVG candle chart per open position (crypto 15m Coinbase, stocks 5m Yahoo, 45 s cache, falls back to journaled candles, honest "no price data" otherwise) with entry/stop/target lines and unrealized P&L. 1 position = full width, 2 = halves (stacked < 900px).
- Account-balance chart from `equity_snapshots` + current equity, labelled SIMULATED; < 2 points shows an empty-state text, never an invented curve.
- `#top` refreshes every 30 s via `/fragment/top` (details stay open). No new deps, no CDN; still read-only and localhost-only (`serve` refuses other hosts).
- Demo of the 2-position split only via `scripts/dashboard_demo.py`: sqlite-backup of the real DB into `/tmp`, two positions with strategy `DEMO_news_momentum` built from real candles, red DEMO banner. The real DB/ledger is never written.

## D84 - Public read-only snapshot on Cloudflare Pages
- The engine and DB stay on the box. `python -m app.main export` renders a static snapshot (index.html, top.html, state.json) from the same read-only collector; every string is scrubbed (paths, e-mails, query URLs, token-like strings, values from .env / credential env vars) before rendering. No controls, no forms.
- Unguessable location: random project name `atlas-<10 hex>` + random 24-char path slug, generated once into git-ignored `var/publish.json`; site root is a decoy "Not found". noindex via meta + `X-Robots-Tag` in `_headers`, robots.txt `Disallow: /`, no-referrer, no-store. This is obscurity, not access control - the snapshot contains only simulated paper-trading data.
- Client refreshes top.html/state.json every 60 s and shows snapshot age (red when > 15 min).
- `scripts/publish.sh` (export + `wrangler pages deploy`, needs CLOUDFLARE_API_TOKEN/ACCOUNT_ID in .env) is cron-able every 5 min; `scripts/publish_loop.sh` exists but is never auto-started.
- Update (2026-11-24): Pages asset upload is not possible through the Cloudflare MCP session (upload JWT rejected), so the first live
  deploy is a Worker on workers.dev that serves the same scrubbed export (`scripts/worker_bundle.py`). `scripts/publish.sh` deploys to
  Pages with `wrangler` using `CLOUDFLARE_API_TOKEN` from the process env only (never .env/repo); account id lives in git-ignored var/publish.json.

## D85 - Alpaca PAPER mirror enabled (approved by Kubiqq 2026-11-24)
- `execution.alpaca_paper_orders_enabled: true`. Every approved internal entry - validated AND forward_test - is mirrored to
  paper-api.alpaca.markets (live host stays on the forbidden list; URL assert unchanged). Supersedes "forward tests never mirrored" from Part A.
- Sizing comes from the ATLAS risk engine on the internal $1,000 ledger (same qty), never from Alpaca's $100k/$200k BP; a mirror whose
  notional exceeds ledger equity is skipped (no leverage). M5 limits unchanged.
- Whole-share stocks -> bracket order; fractional stocks and crypto -> plain market buy (brackets can't carry them), exit mirrored when the
  ledger closes (open legs cancelled, then DELETE position; 404 = already flat). Untradable / non-fractionable -> `alpaca_mirror_skipped`.
- The internal ledger is the source of truth; Alpaca errors are journaled (`alpaca_mirror_failed`) and never alter the internal trade.

## D86 - AI-agnostic, cross-platform hand-off
- `AGENTS.md` is the single instruction file for any coding AI; `CLAUDE.md` and `.github/copilot-instructions.md` are short
  pointer copies (not symlinks - symlinks break on Windows checkouts). `START_CZ.md` = Czech quick start for the owner;
  `docs/CHATGPT_PROMPT.md` states honestly that a chat sandbox can't run the 24/7 loop.
- Launchers `start.sh` / `start.ps1` / `start.bat` / `Makefile`; `scripts/run_loop.py` is the cross-platform loop (same
  STOP-file/pid semantics as run_loop.sh). `tzdata` is added for Windows (zoneinfo). `.gitattributes` pins line endings.

## D87 - Owner-requested manual paper trade (`trade-manual`)
- `python -m app.main trade-manual SYMBOL --stop X --target Y --news-id N [--dry-run]`: only on the owner's explicit request,
  must cite a real `news_events` row. Strategy `manual_news`, validation_status `manual` -> excluded from forward-test stats.
- The normal risk engine runs with ONLY `MANUAL_WAIVABLE` = {strategy_validated_or_forward_test, score_threshold} waived
  (journaled as "WAIVED by owner"); asking to waive anything else raises. All hard limits still apply ($2.50 risk, $10 daily
  stop, 2 positions, no leverage, net R:R >= 2 after costs, quote quality, sessions, SAFE STATE). Mirrored per D85; the
  position is then managed by the regular loop.
- First use 2026-11-24 11:44 Prague: BTC-USD long on the CFTC staff advisory (crypto assets may count toward financial
  resources requirements, cftc.gov press release 9331-26, primary source).

## D88 - Live prices on the public snapshot (browser-side)
- The exported page polls Coinbase Exchange's public, keyless, CORS-enabled ticker (`api.exchange.coinbase.com/products/<SYM>/ticker`)
  every 5 s from the viewer's browser and updates each open crypto position's price, unrealized P&L
  ((px - entry) * qty - entry fees), last candle and mark on its chart, and equity / total / today P&L (+ sum qty * (px - snapshot mark)).
  Positions, trades and history still come only from the box (state.json/top.html refresh every 60 s; publish every 5 min).
- Header shows "LIVE prices (Coinbase, 5 s)"; on any fetch failure the page falls back to snapshot values, labelled.
  Stocks: no free keyless CORS-friendly source -> snapshot price, labelled. Nothing secret is involved (public endpoint, no key).
- Publish interval stays 5 min (~8,640 deploys / 30 days): Cloudflare's free-plan limit is 500 *builds* / month, which only counts
  Pages CI builds (Git); direct uploads via `wrangler pages deploy` create no build (Cloudflare staff, community thread 494717 /
  Discord #pages-help 2024). Retention: 100 most recent deployments + current production always kept, older ones deleted after 30 days.

## D89 - Timeframe switcher on the public dashboard
- Each open crypto position chart gets its own 1m / 5m / 15m / 1h / 4h / 1D switcher (touch-sized buttons; full-width row on
  phones). Candles come client-side from Coinbase Exchange's public candles endpoint (granularity 60/300/900/3600/86400;
  4h = 4 x 1h aggregated on UTC 4h boundaries), 64 bars, refreshed every 30 s; the 5 s live ticker keeps moving the last
  candle and price dot on whichever timeframe is shown. Entry / stop / target lines are redrawn on every timeframe.
- Choice remembered per symbol in localStorage (default 15m); `?tf=1h` preselects. Stocks keep snapshot candles, labelled.
- The buttons only change the view - the page still has no trading controls, forms or POSTs.

## D90 - TradingView Lightweight Charts on the public dashboard
- Vendored `lightweight-charts@5.3.0` standalone build (Apache-2.0) in `app/dashboard/vendor/` with LICENSE + NOTICE; the export
  ships it as `lwc.js` (no CDN). Attribution per the license: NOTICE text + tradingview.com link in the page footer, plus the
  chart `attributionLogo`.
- Position charts: candlesticks with right price scale + time scale (local time), drag/touch pan, wheel/pinch zoom
  (vertical touch drag left to page scrolling on phones), free crosshair with price label, entry/stop/target as dashed price
  lines with axis labels, TradingView-style current-price line + axis label coloured by the last candle (green up / red down),
  live last-candle update every 5 s (new bar opened when the timeframe period rolls), per-chart timeframe switcher (D89).
  Balance chart: line series with price axis and a dashed "start" line, live equity point appended every 5 s.
- The 60 s state refresh now patches cards/position text in place and only re-renders when the set of open positions changes,
  so pan/zoom isn't reset. Server-rendered SVG stays as the no-JS / no-library fallback; stocks stay snapshot-only.

## D91 - Shadow forward test: strategies "learn" only through evidence-based promotion / demotion
- Every live signal with valid long levels - from EVERY strategy, including backtest-failed and unavailable ones, and
  including signals the scanner rejected - opens a SIMULATED trade on a separate append-only shadow ledger
  (`shadow_positions` -> `shadow_trades`, migration 0009): fill = current quote via the same `CostModel` (spread + slippage
  + 10 bps crypto fee), same plan stop / target, sized to the same $2.50 risk budget; one open shadow position per
  strategy + symbol. Managed each cycle on `manage_timeframe` bars with the simulator's rules (stop checked before target,
  stock EOD flatten, crypto max hold). It never touches `positions`, the $1,000 ledger, the risk engine or Alpaca; any shadow
  error is logged and the cycle continues.
- Promotion shadow -> eligible: >= 30 closed shadow trades and, over the last 30, PF >= 1.3, expectancy > 0 R after costs,
  max drawdown <= validation.max_drawdown_pct (5 % = $50 of the $1,000 start). Demotion eligible -> shadow: rolling-30 PF < 1.0.
  Each decision is appended to `strategy_status_log` (append-only, immutable) and to the events log.
- An eligible strategy gets quant state `shadow_promoted` (neutral score 50, like forward test) and passes the risk check
  `strategy_validated_or_forward_test` only while it is still eligible (re-read at risk time). Every other M5 limit
  ($2.50 / trade, $10 / day, 2 positions, no leverage, R:R >= 2 after costs) still applies; real money is never involved.
- No parameter optimisation, no refitting: thresholds are config defaults in `ValidationSettings` with lower bounds that
  forbid loosening below 30 trades / PF 1.3 / PF 1.0. Dashboard section "Strategie (stínový test)" shows n/30, PF, status.

## D92 - Active trade management (main paper ledger AND shadow ledger, same code: app/execution/management.py)
- Inputs: complete 15m bars (ATR14, EMA9/EMA20, RSI14), live price, symbol-tagged news published after entry (last 2 h).
  R = entry - INITIAL stop. Runs each cycle after the normal stop/target/time-exit walk, only if the position is still open.
- SL tightens only (also enforced by DB triggers on positions / shadow_positions): at >= +1.0 R -> breakeven + costs
  (exit at the stop nets >= entry + entry fee after stop slippage and exit fee); from >= +1.5 R trail to
  max(breakeven, min(highest high since entry - 2.0 x ATR14, lowest low of the last 5 complete 15m bars)). Applied only
  if it tightens by >= 0.1 R and stays >= 0.25 ATR below price.
- TP shrinks only (DB trigger: never above the current, hence never above the original), floor price + 0.5 ATR,
  applied only if it shrinks by >= 0.1 R: momentum fade (profit >= +0.5 R, close < EMA9, RSI14 < 50) -> price + 1 ATR;
  volatility drop (ATR14 < 0.5 x ATR14 at entry) -> price + 2 ATR; resistance / liquidity zone (pivot high, 2 bars
  each side, last 96 bars, between the floor and the target) -> pivot - 0.1 ATR; symbol news sentiment turns (mean
  <= -0.25) -> price + 1 ATR. Lowest candidate wins.
- Early exit: in net profit on strong adverse news (hard negative catalyst, or mean sentiment <= -0.5 over >= 2 items) or a
  momentum reversal (2 complete closes < EMA20 and RSI14 < 40). Losing positions exit early ONLY on a hard negative catalyst
  (bankruptcy, exchange hack, delisting, crypto regulatory action, guidance cut, earnings miss, FDA rejection, trial
  failure). Session end / time stop: existing simulator rules (stock EOD flatten, crypto 24 h max hold).
- No adding / averaging down: quantity is immutable (DB trigger); one position per symbol as before.
- Every change goes to append-only, immutable `trade_adjustments` (ledger, rule, old -> new, price, R, reason, Alpaca
  result). Alpaca PAPER: bracket entries -> PATCH the stop / limit leg; market entries (crypto, fractional) have no legs
  at Alpaca, so only exits are mirrored (close_position). Any management error is logged and leaves the stop untouched.

## D93 - Moderately looser ENTRY gates for forward-test strategies (news_momentum), approved by Kubiqq
- validation.forward_test_min_score: 70 -> 60 (previously scoring.min_score_to_trade applied; 60 is the spec floor).
- validation.forward_test_min_reward_risk: 2.0 -> 1.5 net of costs (scanner plan + risk engine), news_momentum only.
- news.catalyst_hours (news_momentum catalyst freshness): 16 -> 20 h (catalyst_max_hours cap 96 h unchanged).
- Unchanged: all other strategies (min score 70, R:R 2.0), $2.50 risk / trade, $10 daily stop, max 2 positions,
  3 consecutive losses end the day, no leverage, no averaging. Failed strategies still never trade in main; promotion only
  via the shadow rule (D91), and promoted strategies use the normal gates (70 / 2.0).

## D94 - SIMULATED 100x isolated leverage on the MAIN paper ledger (explicit user request; overrides the spec's no-leverage rule for the internal ledger only)
- Fictional money only. `execution.paper_leverage: 100` (code default) applies to NEW main-ledger entries; the open BTC
  position #1 stays 1x (not changed retroactively). The brokerage safety flags `leverage_enabled` / `margin_enabled`
  stay false: nothing is borrowed anywhere, no live broker. Shadow ledger and backtests stay unlevered (comparable stats).
- Isolated margin (long): margin = notional / 100; liquidation = entry x (1 - 1/100 + 0.5 % mmr) = entry x 0.995;
  a liquidation exits at entry x 0.99, i.e. the loss is the whole margin plus fees. Fees (10 bps crypto) on the FULL notional.
- Limits (base x 100, capped): risk per trade 0.25 % -> 25 % of equity ($250 at $1,000); margin per position <= 50 % of
  equity; daily stop 1 % -> capped 50 % of day-start equity ($500); no new leveraged trades once equity <= 50 % of the
  $1,000 start ($500); margin + entry and exit fees must fit in cash, so equity can never go negative. Max 2 positions,
  3 losses end the day, no averaging / adding: unchanged.
- Scalp levels for leveraged trades (never wider than the signal's): TP = min(signal TP, fill + 1.25 x ATR14(15m));
  SL distance = min(signal SL distance, TP distance / 1.5, 60 % of the distance to liquidation = 0.3 % of price).
  The stop (after slippage) must sit above liquidation, otherwise the trade is skipped. Min net R:R 1.2 incl. fees on
  the full notional (replaces 2.0 / 1.5 for leveraged entries).
- Alpaca PAPER cannot do 100x: leveraged entries are mirrored at 1x size (qty / 100, i.e. the margin's worth); exits are
  mirrored as before.

## D95 - Scalp config profile (overlay), requested by Kubiqq 2026-11-25

No built-in scalp mode existed (the word "scalp" only referred to D94 tighter TP/SL on leveraged paper fills). Added `config/scalp.yaml`, an overlay loaded on top of `config/default.yaml` via `ATLAS_CONFIG` (D4). Enable with `ATLAS_CONFIG=config/scalp.yaml INTERVAL=30` when starting the paper loop. `default.yaml` is unchanged; unset the env var to revert.

Intent: more frequent, smaller, shorter PAPER trades. Changes vs default:

- Scanner: stock 5m -> 1m, crypto 15m -> 5m (not 1m: round-trip costs vs 1m crypto moves), lookback 400 -> 180 bars.
- Hold / cooldown: crypto max hold 24 h -> 2 h; symbol cooldown after a loss 60 min -> 20 min (still a cooldown).
- Signal gates: `min_score_to_trade` 70 -> 60 (spec floor, same as D93 forward-test floor). Strategy entry thresholds (min_rvol, min_roc, donchian, squeeze, imbalance, pullback) lowered; proposed `target_r` 2.5 -> 2.0.
- Leveraged scalp levels: `lev_tp_atr` 1.25 -> 0.75 (TP still never wider than the signal; SL still min(signal, TP/1.5, 60 % of the way to liquidation)).
- Loop interval (env, not YAML): 60 s -> 30 s recommended.

Unchanged (not loosened): `execution.mode: paper`, `leverage_enabled` / `margin_enabled` false, no shorting, no averaging / martingale, require SL and TP, risk per trade 0.25 % (leveraged cap 25 %), daily loss 1 % (leveraged cap 50 %), max 2 positions, 3 consecutive losses end the day, `min_reward_risk` 2.0 / `lev_min_reward_risk` 1.2, kill switch. No GitHub push, no live trading.

## D96 - Paper scalp: lower score floor and lift the hard gates that blocked every automatic entry (Kubiqq 2026-11-25)

ATLAS has never opened a trade automatically. The only closed position (#1 BTC-USD, +$2.59) was a MANUAL entry (`strategy=manual_news`, `signal_id=None`, `validation_status=manual`). All 15 automatic signals ever persisted were `status=rejected` and never reached the risk engine (`trader` only picks `status='new'`).

Why they were rejected (binding constraints, not just "score 70"):

- Score distribution: 36.17–61.67 (mean 48.9). Typical cluster 42–56. The 60/70 score floor would have blocked most of them, but they already died earlier.
- 13/15: net R:R after a nearby-resistance *target cap* was -0.43 to 0.60, below the 2.0 (then 1.2 leveraged) minimum. Sometimes the capped target was below entry (negative R:R).
- 2/15: "stop too wide" (> 3 ATR), one also failed backtest validation.
- 14/15 `validation_status=unavailable`, 1 `failed`. Even a complete signal would have been blocked by `strategy_validated_or_forward_test` (no strategy is OOS-validated; only `news_momentum` was on the forward-test list, and it never fired). Missing quant also marks the signal `incomplete`.

Kubiqq explicitly approved loosening this for PAPER scalping. Overlay-only (`config/scalp.yaml`) plus the minimum code to honour those settings:

- `scoring.min_score_to_trade` and `validation.forward_test_min_score`: 60 → 40 (config validators now allow 0–100 so the overlay can go below the old spec floor of 60; default.yaml stays 70 / 60).
- `scanner.cap_target_by_resistance: false` (default remains true; backtests unchanged).
- `scanner.max_stop_atr: 6` (default remains 3).
- `validation.paper_trade_unvalidated: true`: failed/unavailable strategies get a neutral quant score and may paper-trade on the internal $1,000 ledger (forward-test path). Default remains false.
- `risk.lev_tp_atr`: 0.75 → 1.5 (max). D95's 0.75 ATR targets could not clear net R:R 1.2 after crypto fees; SL still never wider than the signal or 60 % of the way to liquidation.

Unchanged: `execution.mode: paper`, `leverage_enabled` / `margin_enabled` false, risk per trade 0.25 % (leveraged cap 25 %), daily loss 1 % (leveraged cap 50 %), max 2 positions, 3 consecutive losses end the day, require SL/TP, no averaging / martingale, kill switch, `min_reward_risk` 2.0 / `lev_min_reward_risk` 1.2. No GitHub push, no live trading.

## D97 - Paper scalp: lower net reward/risk floors (Kubiqq 2026-11-25)

After D96, automatic entries were still rejected on net R:R (dashboard examples: `0.34 < 1.2`, `1.00 < 1.2`). The binding gate with `paper_leverage: 100` is `risk.lev_min_reward_risk` (scanner `build_plan` and the risk engine). Kubiqq asked to loosen only those floors in `config/scalp.yaml`:

- `risk.min_reward_risk`: 2.0 -> 1.5 (unlevered / default profile stays 2.0; validator already allowed >= 1.0)
- `risk.lev_min_reward_risk`: 1.2 -> 1.0 (config default stays 1.2; validator floor lowered 1.2 -> 1.0 so the overlay can load)

Unchanged: `execution.mode: paper`, `leverage_enabled` / `margin_enabled` false, risk per trade 0.25 % (leveraged cap 25 %), daily loss 1 % (leveraged cap 50 %), max 2 positions, 3 consecutive losses end the day, require SL/TP, no averaging / martingale, kill switch, D96 score 40 / no resistance cap / paper_trade_unvalidated. No GitHub push, no live trading.

## D98 - Do not SAFE-STATE halt on a stale cycle-start `now` after sleep (2026-11-26)

Root cause: `PaperTrader.run_once` captured `now = datetime.now(UTC)` once and passed it into `get_candles` / `validate_candles`. After the box slept mid-cycle (or a cycle ran longer than `FUTURE_TOLERANCE_S`), that as-of lagged the wall clock. Freshly fetched bars (the rest of yesterday's session, or crypto bars from this morning) then failed `open_time > now + tolerance` ("timestamp in the future") and already-closed 15m bars that were still marked forming failed "incomplete candle is not the last one". Both paths halt (`halt_on_invalid_data`). Event timestamps used a fresh `utcnow()`, so the log showed "today 07:25" rejecting "yesterday 00:50 / last-night 18:45" bars.

Fix:
- `validate_candles` / `label_freshness` compare timezone-aware UTC instants; naive values are treated as UTC (not local CET).
- Live engine fetches always take a fresh `wall_clock()` and, when the caller's as-of is behind the wall clock *and* the series contains bars that already existed by then, refresh the as-of and retag `is_complete`. Backtests whose bars all sit at or before their as-of are unchanged.
- Tolerance is 120 s (clock skew / Yahoo's current snapshot bar). Bars still in the future vs the wall clock remain invalid. Stale / closed-market data stays DELAYED, not a halt.

The overnight NVDA/QQQ paper positions were closed by `manage_position` catch-up on wake (NVDA take-profit, QQQ stop-loss) before this fix; they were not edited by hand.


## D98 — wide universe, quarantine instead of global halt, fixed dashboard URL (2026-11-27)

- Watchlists grew to 90 stocks/ETFs + 40 crypto pairs; trade cycles scan rotating batches
  (`scanner.stock_batch_size` 30, `crypto_batch_size` 14, cursor in `system_state`); stocks only in the US regular session.
- News ingest scales: Yahoo ticker RSS is fetched 10 tickers per request, SEC filings rotate 12 tickers per ingest
  (`news.sec_max_tickers`), and already-stored headlines skip the FinBERT pass.
- Divergent / missing / invalid data on a symbol outside `data.core_symbols` quarantines that symbol for the cycle
  instead of halting everything (a BLUR-USD Coinbase/Binance gap halted the whole bot in a local test). Core symbols
  (the previous 11) keep the global SAFE STATE.
- Root cause of the "no scans for a day" report: CI never had `var/publish.json` (git-ignored), so each run published
  to a brand-new random Cloudflare Pages project; the user's URL kept the last box snapshot. Project + slug now come
  from GitHub secrets and the workflow refuses to publish without them.
- New Czech dashboard (static template + data.json) with the TradingView tv.js widget; `export` raises if the template
  lacks it. Risk rules unchanged (min RR 1.2, Bybit fees on crypto, Alpaca fees on stocks).
- D98 addendum: quote-level problems (invalid / crossed / divergent / missing quote) on non-core symbols no longer
  halt; the trader refuses to trade a divergent quote instead. After the 27.11 US early close an empty Alpaca quote
  for RIOT had halted everything. `ops/resume.txt` + `scripts/apply_resume.py` give CI a one-shot, idempotent resume.


## D99 — evidence-based filter/exit tuning + dashboard error fixes (2026-11-27)

Evidence (scripts/research/outcomes.py on the live DB, 24.–27.11, 168 signals with known outcome; and
scripts/research/tune.py + sweep.py, 60 days of free history: 40 crypto pairs on Coinbase 15m, 8 core stocks on
Alpaca 5m; live CostModel + Bybit/Alpaca fees, stop-first, portfolio max 2 open; in-sample 27.9.–7.11., holdout
7.11.–27.11.):
- The D94 100x scalp clamp put the stop at <= ~0.3 % of price, inside normal 15m noise, and the ~0.17 % crypto
  round-trip cost was a large share of each R. Replaying the live pipeline: 2,286 trades IS, win 19.5 %, -0.41 R
  per trade after fees; holdout 1,048 trades, win 18 %, -0.46 R.
- Crypto trend_continuation was the biggest loser in every variant (live: 12.5 % win; backtest -0.39 R / -0.40 R
  with ATR exits). Crypto orderbook_imbalance (not backtestable; live: 30 signals, 26.7 % win, -0.28 R) too.
- Rejections for "net R:R too low" WITHOUT a resistance cap would have won (+0.30 R, 65 %); capped ones lost
  (-0.18 R). The resistance cap is right in general but wrong on momentum breakouts.
- 1h/4h trend filters and RSI 45–70 did not hold up out of sample (fewer trades, worse holdout) - not adopted.

Changes (main leveraged ledger only; unlevered/shadow/backtest keep strategy stops):
- `risk.exit_mode: atr`: SL = entry - 1.5 x ATR14, TP = entry + 2.0 x ATR14 (scan timeframe), re-based on the fill.
- Leverage adapts per trade (<= 100x) so the SL stays within 60 % of the liquidation distance; $ risk per trade is
  unchanged (sizing by stop distance), only margin differs.
- Resistance still caps the target unless the bar is a momentum breakout (close > prior 20-bar high, rvol >= 1.5).
- Stocks need rvol20 >= 1.2. Crypto trend_continuation + orderbook_imbalance disabled.
- Candidates are executed best net R:R first (expected value), then by score.
- Min net R:R stays 1.2 after real fees (1.5/2.0 ATR = 1.33 gross; the 1.2 floor drops trades where costs eat it).

Result (R per trade after fees): crypto IS 63 trades, 51 % win, +0.13 R, max DD 11 R; holdout 26 trades, 58 %,
+0.28 R, DD 3 R. Stocks improve (-0.48 -> -0.06 R IS, -0.29 -> -0.16 R holdout) but stay negative: no stock
variant was positive in the 60-day sample, so stocks remain on watch (candidate for shadow-only if live keeps losing).
Small samples - not a guarantee.

Dashboard errors (root causes):
- "alpaca: empty quote (bid/ask 0)": stock quotes requested right after the 13:00 ET early close, when Alpaca's IEX
  book is empty. Now an empty book is `EmptyBook` (that source just has no quote: info event, no error, no halt), and
  stock entries are refused before quoting when the regular session is closed.
- "UNIQUE constraint failed: news_events.content_hash": two overlapping ingests stored the same headline between the
  check and the insert. The insert now treats that as "already stored".
- "no column named is_complete": a local run of an older build against the renamed column (code uses
  `is_complete_candle`); nothing left to fix in code.
- Migration 0012 marks these as resolved; the dashboard shows only unresolved errors from the last 24 h.


## D100 — stock strategy research, market regime x strategy matrix, stocks watch-only (2026-11-27)

Data: Alpaca free IEX bars for all 90 watchlist stocks: daily since 07/2020 and 15m for ~13 months
(scripts/research/stock_data.py, stock_strats.py). $0 commission, slippage 2.5 bps for the 30 most liquid names
and 6 bps for the rest (D101). Long only. Max 2 open positions. Split: daily strategies IS before 2025-01-01 / OOS
after; intraday IS before 2026-07-01 / OOS after. R = entry - initial stop.

Published strategies tested (adapted):
- Connors RSI(2) (Connors & Alvarez, *Short Term Trading Strategies That Work*, 2008): close > SMA200 and
  RSI(2) < 5/10/15, buy the close, exit when the close > SMA5. Added a k x ATR(10) stop and a 10-day max hold.
  Best: RSI<5, 2 ATR. IS 273 trades, 61 %, +0.04 R. OOS 206 trades, 64 %, -0.01 R. Overnight hold.
- IBS mean reversion (Pagonidis, "The IBS Effect", 2014): IBS < 0.1/0.2/0.3 above SMA200, exit at the first
  close above the prior high. Best: IBS<0.2, 3 ATR. IS 401 trades, +0.035 R. OOS 246 trades, 65 %, +0.022 R.
  Overnight hold.
- Opening-range breakout on "stocks in play" (Zarattini, Barbon & Aziz 2024): bullish first 15m bar with
  relative volume >= 1.5/2.5 or top-N by relative volume. Stop at the opening-range low or 0.1 x ATR. Flat at the
  close. All variants negative IS (-0.01 to -0.44 R). Best OOS: +0.05 R (rvol 2.5, range-low stop). Not robust.
- VWAP trend (Zarattini & Aziz 2023, "VWAP: the Holy Grail for Day Trading Systems"): 15m cross above the
  session VWAP, exit below VWAP or at the close. -0.15 to -0.33 R in both IS and OOS.
- Gap fill (Connors & Raschke, *Street Smarts*, 1995): gap down 0.5–3 % in an uptrend, target the prior close.
  -0.02 to -0.13 R in both IS and OOS.

Regime (app/regime.py; daily SPY for stocks, BTC-USD for crypto, completed bars only):
- Trend: bull = close > SMA50 and SMA50 rising over 10 days; bear = the opposite; otherwise sideways.
- Volatility: ATR14/close vs its 252-day median (high / low).

Rule: a strategy is enabled in a regime only if that cell is positive both IS and OOS with >= 20 trades each.
- Stocks: only overnight mean reversion qualifies. RSI(2) works in bull/high (OOS 60 trades, 78 %, +0.16 R) and
  sideways/high (29 trades, +0.11 R); it loses in bear/high (-0.22 R) and bull/low (-0.07 R). IBS qualifies in
  sideways/high (+0.18 R). ORB passes only in bull/low (+0.04 / +0.10 R) and fails at rvol 1.5 (-0.23 R): not
  robust. No intraday strategy qualifies.
- The bot is day-trade only (`stock_overnight_holding` is a Literal[False] safety invariant). The swing strategies
  are therefore not shipped. `regime.stock_watch_only: true` keeps scanning and logging stock signals but opens
  no stock trades. The matrix lists the old stock strategies as off in every regime.
- Enabling RSI(2)/IBS needs explicit approval to allow overnight holds, plus daily-bar signals at the close.
- Crypto (D99 set, D101 fees; IS = BTC/ETH/SOL 15m from 11/2024 to 05/2026; OOS = after that plus 40 pairs over
  60 days):
  - bear/high: OOS 25 trades, 56 %, +0.27 R.
  - bull/low: OOS 56 trades, 59 %, +0.33 R.
  - sideways/low: 5 trades, all lost.
  - Other cells have < 20 trades.
  - Enabled in bear/high and bull/low only. The matrix OOS is 81 trades, 58 %, +0.31 R, max DD 5 R, against
    87 trades, +0.22 R, DD 11 R for all regimes.
  - The crypto IS cells are thin (<= 18 trades), and choosing cells on OOS data is itself a form of fitting.
    Treat this as provisional.
- The dashboard shows a "Market mood" card. A blocked signal reads "Skipped: this strategy is off in sideways,
  high-volatility markets."
- The regime is read straight from the providers, so a bad daily payload can never trigger SAFE STATE.


## D101 — cheapest realistic fees (2026-11-27)

- Crypto (Bybit USDT perps, non-VIP):
  - Entries are post-only limit buys at the bid: maker 0.02 %, about 1 bp slippage. Each entry fills only if a
    later quote trades at or below the limit within 15 minutes; otherwise there is no trade.
  - Take-profits are limit orders: maker 0.02 %, 1 bp.
  - Stop-loss, time and manual exits are market orders: taker 0.055 %, 3 bps.
- Stocks: Alpaca $0 commission. Slippage is 3 bps on top of the real bid/ask spread from the quote. The research
  used 2.5 bps for the top-30 liquidity names and 6 bps for the rest.
- The R:R gate still uses the old all-taker costs, which keeps entry quality conservative. With maker costs in
  the gate, many marginal setups passed and expectancy collapsed:
  - maker costs in the gate: IS 337 trades, +0.01 R; OOS 122 trades, +0.016 R.
  - all-taker gate, maker fees charged: IS 62 trades, 53 %, +0.20 R; OOS 25 trades, 56 %, +0.27 R.
  - Before (all taker): IS 63 trades, +0.13 R; OOS 26 trades, +0.28 R.
- The backtest models the no-fill risk: the next bar must trade through the limit. Stocks: the change in
  slippage moved results by at most about 0.03 R; no conclusion changed.

## D102 — Local LLM (Qwen2.5-3B) for news summary + final veto check (2026-11-27)
- **What:** Qwen2.5-3B-Instruct Q4_K_M GGUF on CPU via llama.cpp `llama-server` (b12818), started in the background by the
  workflow so it loads while deps install; model + binary cached with actions/cache (`llm-qwen25-3b-q4km-llamacpp-b12818-v1`).
- **Job 1:** one plain-English news summary per run (≤4 bullets, top |FinBERT| headlines of the last 12 h) → dashboard
  "News summary" card + first item of the News analyst step.
- **Job 2:** final check of the top ≤3 candidates right before entry (setup, regime, FinBERT, 24 h headlines) → JSON
  `{decision: APPROVE|VETO, reason}` (grammar-constrained). VETO blocks the entry (`llm veto: …` → "Blocked by the AI final
  check: …" in Filter/Entry). It can only remove trades, never add or loosen rules; it may not veto because of the regime.
- **Safety:** `llm.enabled` flag; hard budget 60 s of LLM time per Actions run (tracked in system_state across cycles),
  per-call timeout = min(25 s, budget left). Server down / timeout / bad JSON / budget gone → log `llm_fallback` and
  behave exactly as before (entry proceeds). FinBERT stays.
- **Local timings (8-core box):** load 2 s, summary 5–13 s, check 1.7–2.0 s. Actions timings: see run logs ("LLM loaded in",
  "LLM budget").

## D103 — Connors RSI(2) overnight swing for stocks (owner-approved overnight exception, paper only) (2026-11-27)
- **Approval:** Kubiqq approved overnight holds for THIS strategy only. `risk.stock_overnight_holding` stays
  `Literal[False]`; every intraday stock strategy stays watch-only and is still flattened before the close.
- **Rules (as backtested in D100, `app/strategies/swing.py`):** once per trading day at 15:45–15:59 New York
  (21:45–21:59 Prague; early-close days use their own close), daily bars incl. today's bar so far: close > SMA200 and
  RSI(2) < 5 → buy near the close. Stop = entry − 2 × ATR(10). Exits: close back above SMA5 (checked 15:45–15:59, never on
  the entry day), 10 trading days, or a 2.2 R profit cap (needed for the R:R gate; backtest impact nil: OOS +0.151 R
  without vs +0.151 R with a 2 R cap).
- **Regime:** only SPY bull/high and sideways/high (`regime.matrix.stock.rsi2_swing`); fails CLOSED when the regime is
  unknown. Gated combined backtest: IS 85 trades, 66 %, +0.07 R; OOS 82 trades, 78 %, +0.15 R, max DD 3 R.
- **Risk:** unlevered (`swing.leverage: Literal[1.0]`), normal non-leveraged limits (0.25 % risk/trade, 1 % daily loss,
  max open positions, cooldown, quote checks), max 2 overnight positions, own entry window check
  (`swing_entry_window`), validation `forward_test` (judged after 30 trades). The Qwen veto (D102) applies.
- **Gap risk:** while the market is closed the position is not managed; next session only regular-session bars are
  used, so a gap through the stop fills at the 09:30 open (minus slippage), not at the stop. Max loss is the
  unlevered notional (≤ 50 % of equity), not just 1 R.
- **Dashboard:** strategy "Overnight dip-buy (RSI-2)", the position card shows "Held overnight" plus the plain-English
  entry reason; exits "Bounced back above its 5-day average" / "Held the maximum 10 trading days".
- **Note:** the Alpaca paper mirror sends stock orders as `day` orders; the internal ledger stays the source of truth
  and closes the mirror when it exits.

## D104 — Adaptive learning: post-trade reviews, live scorecard, weekly bounded self-tuning (2026-11-27)
- **Post-trade review** (`app/learning/review.py`, table `trade_reviews`): every closed main AND shadow trade once,
  with entry features (strategy, regime, RSI, ATR, volume ratio, distance to resistance in ATR, NY hour, FinBERT,
  Qwen verdict, entry drift, hold time; the scanner now stores `features` + `regime` in the signal evidence). Loss
  causes by rule: `gap` (filled below the stop), `noise` (stop < 1 ATR or stopped within 20 min), `against_trend`,
  `news` (FinBERT <= -0.15 at entry or negative headline while held), `late_entry` (RSI >= 70, drift > 0.15 R or
  resistance < 0.5 ATR away), else `unclear`. Optional one-sentence Qwen lesson (1 per cycle, after the veto and the
  summary, inside the 60 s budget).
- **Live scorecard** (`app/learning/scorecard.py`): last 20 main-ledger trades per strategy (+ per-regime view).
  6 losses in a row or avg <= -0.3 R (>= 8 trades) -> paused (signals rejected, "Paused by learning ..."); the shadow
  ledger keeps tracking it and it is re-enabled once >= 5 shadow trades since the pause average > 0 R. Avg < 0 R ->
  half risk budget (`Proposal.risk_mult`, clamped to <= 1: learning can never increase size).
- **Weekly self-tuning** (`.github/workflows/learn.yml`, Sundays 03:17 UTC + manual): walk-forward backtest of the
  current values vs every one-step neighbour in a bounded grid (`app/learning/params.py`): overnight dip-buy RSI
  threshold 3–7 and stop 1.5–3 x ATR (daily bars, last 365 days = OOS); crypto ATR stop 1.25–2, target 1.75–3,
  volume-ratio floor 0–2 (15m, 60 d, last 20 d = OOS), regime-gated, live fee/slippage model. Adopt only if better
  in-sample AND >= +0.02 R better out-of-sample with >= 30 (swing) / 20 (crypto) OOS trades and positive OOS
  expectancy; max one step per group per week. Auto-revert first: if >= 10 live trades after a change average
  0.15 R worse than before (or < -0.25 R), the old value returns.
- **Hard rails never learnable:** only GRID keys are read from the params file (anything else is ignored); target/stop
  >= 1.2; risk limits, leverage caps, min R:R gates, kill switch and fee model are not in the grid.
- **Versioning:** `var/params.json` (version, params, history with reasons, last weekly run) is committed to the
  `state` branch by the weekly job and loaded by the trade loop (`ATLAS_PARAMS`); pauses / size changes go to the
  `learning_events` table and `var/learning_log.json` on `state`. `scripts/commit_state.sh` commits single files to
  `state` without clobbering the other writer (retry on a push race).
- **Dashboard:** "Learning" card: setting changes, pauses / size changes, most common loss causes, latest AI lessons,
  last weekly self-check.
- **First local run (2026-11-27):** crypto: no change (neighbours worse in-sample; tighter R:R ratios fail the
  1.2 gate). Overnight dip-buy: stop 2.0 -> 1.5 x ATR would pass (IS +0.245 vs +0.198 R, OOS +0.334 vs +0.229 R over 48
  trades), so the first scheduled run may adopt it.
- **Ops fix (found while verifying D104):** the state DB had reached 98.3 MiB (GitHub hard limit 100 MiB), mostly
  the raw intraday candle cache. Each run now prunes candle observations older than 3 days and per-symbol scan
  summaries older than 3 days, then VACUUMs (`app/database/retention.py`, `app.main prune`): 98 -> 49 MB. Trades,
  signals, reviews, the risk journal and news are never pruned. Also fixed `learn export` (local `Path` shadowing).

## D105 — Multi-agent analysis: four analysts, a consensus, and the Risk Engine's final word (2026-11-28)
- **Analysts** (`app/agents/analysts.py`, pure deterministic functions, no extra LLM calls): each returns `{score 0-100,
  stance APPROVE (>=60) / NEUTRAL / REJECT (<40), plain-English reason}`.
  *Market* (D100 regime allowed?, regime trend, benchmark trend, breadth = share of watched symbols trending up);
  *Technical* (net R:R, trend, RSI, volume ratio, room to the next resistance in ATR; the overnight dip-buy ignores
  trend / RSI because it buys weakness on purpose); *News* (FinBERT tone, verified catalysts / negatives, macro, and the
  D102 Qwen APPROVE / VETO, no new call); *Strategy* (D104 scorecard: paused / reduced / healthy, validation state,
  recent R and loss streak). A **hard** REJECT is a clear concrete reason (regime off, resistance on the entry or
  R:R < 0.8, Qwen veto / verified negative news / FinBERT <= -0.35, strategy paused).
- **Consensus** (`app/agents/consensus.py`): weighted score Technical 35 % / Market 25 % / Strategy 20 % / News 20 %.
  Any hard REJECT from these four removes the trade (always on). With `agents.enforce: true` the score also gates
  (< 35 removes, < 50 halves). The size multiplier is the min of the strategy scorecard multiplier and the consensus
  downsize and is clamped to <= 1; analysts can only remove or shrink, never enlarge, add, waive a check or touch a
  stop / target / leverage.
- **Risk Engine last** (`PaperTrader.execute_signal`): whatever survives goes to the unchanged `RiskEngine.evaluate`,
  and its verdict (all hard rails: leverage, stop-before-liquidation, exposure, drawdown floor, daily loss, max
  positions, gap / overnight rules, R:R) is the fifth verdict and the final call. Nothing opens a position without its
  approval; a team failure just falls through to the Risk Engine alone (fail closed on the engine, never open on the team).
- **Persistence:** table `agent_reviews` (one row per candidate: five verdicts as JSON, consensus, final decision / by /
  why); pruned with the state DB (`agents.retention_days: 14`, `app.main prune`). Candidates stopped before the team
  (scanner rejects) are re-scored for the dashboard as "near miss" previews, not stored.
- **Out-of-sample sanity check** (`scripts/research/agents_oos.py`; Market + Technical reconstructed from history, News /
  Strategy neutral, current live parameters, regime-gated, costs included, same portfolio replay):
  crypto (15m, 60 d, OOS = last 20 d): before and after the team **56 -> 56 trades in-sample, +0.33 R; 25 -> 25 OOS
  trades, +0.27 R** (no trade is cut, hard rejects never fire because the scanner already enforces those rules); overnight
  dip-buy (daily, 365 d): **101 -> 101 in-sample, +0.20 R; 46 -> 46 OOS, +0.23 R**. The score itself is NOT predictive:
  raw crypto setups with team score < 60 averaged +0.63 R (18), 60-70 +0.36 R (68), 70+ +0.10 R (33). So the score
  must not gate trades: **default is advisory (`enforce: false`)**, only clear rejects act. Revisit with live data.
- **Dashboard (Trades tab):** "Analyst team" card (first on the tab): live / last trade and the top candidates of the
  last 24 h, five chips (score + colour), expand for each reason and the Risk Engine's final call.
- **Tests:** `tests/test_d105.py` (risk veto always wins, analysts cannot loosen rails or raise size, consensus
  weights / hard rejects / advisory vs enforced, persistence + pruning, dashboard view).

## D106 — Shrink to the liquidity cap instead of rejecting (2026-11-28)
- **Rule (unchanged):** a new order may be at most `execution.max_order_pct_bar_dollar_volume` (1%) of average bar
  dollar volume. Leverage is not changed.
- **Change:** if the sized order would exceed that cap, the Risk Engine now **shrinks qty/notional to the cap**
  (floored to the lot step, so it never rounds up through the cap) and **re-runs the other rails** on the smaller
  order (net R:R, min notional / fees, risk %, cash/margin, stop-before-liquidation). It rejects only if the
  downsized order still fails a rail or is too small to be meaningful (`min_notional_usd`).
- **Why:** at 100x isolated leverage the size hits ~50% of equity in notional (~$70k on a $1,400 account). That
  routinely failed the 1% cap on ETH/SOL (18–42% of bar volume) even when the setup was otherwise valid. The cap is
  a limit on size, not a reason to skip a good idea at a smaller size.
- **Audit / dashboard:** check `order_vs_liquidity` still exists and now *passes* after the shrink; its detail and
  `risk_evaluations.details_json.note` (and the system event `size_reduced_liquidity`) use the plain-English sentence
  **"Size reduced to fit market liquidity"**, shown on the open/closed trade cards and in the Analyst team's Risk
  Engine verdict.
- **Replay of the Thu 26 / Fri 27 candidates** (same fills, post-scalp levels, 100x, $1,394.80 equity, recorded
  bar volume, then-live rails: market entry / lev_min R:R 1.0 / min score 40). ETH-USD #68 volatility_expansion and
  #69 trend_continuation: size shrinks to $3,741.92 notional (2.197331 ETH, 1% of $374,192 ADV, 100x unchanged,
  note set) and is **still rejected on net R:R 0.789 < 1.0** — liquidity now passes. SOL-USD #77 trend_continuation
  and #79 orderbook_imbalance: **approved** at $1,673.43 / $1,708.07 notional (22.791958 / 23.263711 SOL, 100x
  unchanged, planned risk $7.36 / $7.51, net R:R 1.253, note "Size reduced to fit market liquidity").

## D107 — Bybit book-walk liquidity cap (2026-11-28)
- **Replaces** the crypto cap of 1% of a single 5m/15m bar's dollar volume (one venue). That rail treated a $70k
  SOL/ETH order as 18–42% of *one bar* and shrank it to ~$1.7k / ~$7 risk, which is not how Bybit linear perps
  trade (majors turn over hundreds of millions to billions a day).
- **New cap (crypto):** at decision time, fetch the Bybit USDT-perp order book (public `/v5/market/orderbook`,
  no keys, never a trading endpoint) and take the largest notional whose VWAP stays within **5 bps of mid for
  BTC/ETH/SOL** and **10 bps for other alts**, walking the book. Also cap at **0.05% of 24h turnover**
  (`/v5/market/tickers`). The cap is `min(book_walk, turnover)`. Leverage is not changed.
- **D106 kept:** if the sized order exceeds the cap, shrink qty/notional to the cap (floored to the lot step)
  and re-run the other rails (net R:R, min notional, risk %, cash/margin, stop-before-liquidation). Dashboard
  sentence remains **"Size reduced to fit market liquidity"**.
- **Fallback:** stocks, and crypto when the Bybit book/ticker is unavailable, still use 1% of average bar dollar
  volume. Bybit quotes are **not** mixed into the spot price consensus (perp/spot basis).
- **Paper fills:** market entries/exits charge the walk VWAP when a book is on the quote; post-only limit entries
  stay at the bid (D101). Stop-market fills keep the bar-trigger price and add the book's touch-to-VWAP impact
  so P&L is not optimistic vs a stale book.
- **Unchanged:** min R:R, min score, stop-before-liquidation, leverage, the 50% notional cap.
- **Live caps (Sat 28 Nov 2026, Europe/Prague, Bybit linear 15m/24h + 200-level book):** the new cap was the 0.05%
  turnover rail on every name checked (book walk allowed more). BTC $1.60M (old 15m 1% $306k), ETH $505k (old $117k),
  SOL $127k (old $28k; the Fri 27 production cap on spot bars was only $1.67k–$1.71k), XRP $67k, SUI $16k, LINK $8.7k,
  BNB $7.1k, AVAX $5.4k.
- **Fri 27 SOL replay** (signals #77, #79, recorded fills/levels, $1,394.80 equity, 100x, then-live R:R 1.0 / score 40,
  live Sat book/turnover as the liquidity proxy): both **approved** at **$9,515.84 notional**, **$41.84 planned risk
  (3%)**, qty 129.604687, net R:R 1.253, 100x unchanged, no downsize (new cap ~$127k). Under D106 they would have been
  approved only at the $1.67k–$1.71k bar cap with ~$7 risk.

## D108 — 3% risk per trade (2026-11-28)
- **Per-trade risk** is **3% of equity** for unlevered and 100x paper alike (`max_risk_per_trade_pct: 3`,
  `lev_max_risk_per_trade_pct: 3`, so `min(3% × L, 3%) = 3%`). This replaces the D94 scaled budget
  (0.25% × 100 = 25%). After D106's liquidity shrink the effective risk on the Fri SOL candidates was ~0.5%
  of equity (~$7); 3% is the intended size, not a loosening of R:R / score / liquidation rails.
- **Daily loss stop 9%** (`max_daily_loss_pct` and `lev_max_daily_loss_pct`), **max 2 open positions** (concurrent heat 3% × 2 = 6%). A 3% trade is no longer blocked by a 1% daily cap.
- **RSI(2) overnight (D103):** still unlevered, still `swing.max_positions: 2`, still uses the **50% of equity
  notional** cap (`max_position_pct_equity`) as the gap-worst-case limit. It *may* take the 3% risk budget
  when the 2×ATR stop is tight enough that 3% / stop-distance ≤ 50% notional; when the stop is wider, size
  stays capped at 50% notional and planned risk comes in below 3%. Overnight never uses leverage.

## D109 — temporary paper fee-off window (2026-11-28)
- **Request:** Kubiqq asked to turn paper fees off until tomorrow so he can see how the bot
  behaves without them, and to turn them back on automatically tomorrow ("zítra je zas vrát").
- **Window:** `fees.disabled_from: 2026-11-28T17:00:00+01:00` to
  `fees.disabled_until: 2026-11-29T18:00:00+01:00` (Europe/Prague). Fees are off for any
  evaluation / fill whose timestamp is in `[from, until)` and come back **on at 18:00 sharp**.
  A call that does not pass a timestamp keeps charging (so unit tests and historical backtests
  are not wall-clock dependent). Historical bar times fall outside the window, so research
  backtests stay on the live fee model.
- **What is waived:** taker / maker fee bps and the per-order commission, in fills, in the
  Risk Engine's net R:R / cash-and-fee / sizing maths, in the scanner's net R:R and
  vol-vs-cost gates (`cost_bps_per_side`), and in trade-management exit-fee terms. There is
  no perpetual-funding model in ATLAS, so nothing else to switch.
- **What stays on:** slippage (maker and taker) and the D107 Bybit book-walk VWAP fill. Those
  are not fees.
- **R:R during the window:** the net R:R filter (scanner and Risk Engine) is computed
  **without fee terms**, so some setups that would fail "after fees" can pass. Slippage and
  spread stay in the number. After the deadline the same setup is judged with fees again.
- **Shadow accounting:** every waived fill stores `fee_usd = 0` (what was charged) plus
  `gross_fee_usd` (what the fee would have been) and `fees_waived = 1`. Positions keep
  `fees_usd` as the charged total, `gross_fees_usd` as the would-be total, and `fees_waived = 1`
  if any fill in the trade was waived. An entry opened in the window and closed after 18:00
  keeps the entry waiver and **charges the exit fee**. Realized P&L is price change minus
  charged fees; with-fees shadow P&L is price change minus `gross_fees_usd`.
- **Dashboard:** on the Home card, a small note "Test bez poplatků do ne 29.11 18:00" plus
  window P&L without fees vs with fees. Hidden automatically after the deadline (export time
  and in the browser, so a slightly stale snapshot also disappears at 18:00).
- **Reverse:** originally after 29.11 18:00; **extended by D111** to Mon 30.11 18:00. To end the
  test early, delete or move `fees.disabled_until` in `config/default.yaml`. Leave the new DB columns: they are
  harmless when fees are on (`gross_fees_usd` equals `fees_usd`, `fees_waived = 0`).
- **Tests:** `tests/test_d109.py`.
- **Follow-up (same evening):** the 18:32 / 18:34 Prague SKY-USD "after fees, 1.01x (needs 1.2x)"
  rejects were case (a), not just wording. `PaperTrader.run_once` called `Scanner.run()` without
  `now`, so `cost_bps_per_side(..., at=None)` kept charging the 5.5 bps taker fee. Recomputed:
  18:32 0.962 with fees / 1.083 without; 18:34 1.005 / 1.131. Both still under 1.2, and depth
  also failed, so the skip stays, but the number was the with-fees one. Fix: pass `now` into
  `Scanner.run`, default the clock at the start of a scan, and during the window the dashboard
  says "after slippage/spread (fees off for test)".

## D110 — temporary paper slippage-off in the same window (2026-11-28)
- **Request:** Kubiqq asked to turn slippage off too ("Vypni i skluz"), for the same test
  window as D109, auto-expiring Sun 29.11 18:00 Europe/Prague.
- **Window / flag:** same `fees.disabled_from` / `fees.disabled_until` as D109, plus
  `fees.disable_slippage: true`. `settings.slippage_off(at)` is true only when the flag is
  set and `at` is in `[from, until)`. A call that does not pass a timestamp keeps charging
  (tests, backtests, and any forgotten clock stay realistic). The live scanner still defaults
  a real clock at the start of `run()` (same bug class as the D109 follow-up) and
  `PaperTrader.run_once` still forwards `now`.
- **What is waived:** modeled taker/maker slippage, assumed half-spread in a fill when no
  bid/ask is present, the D107 Bybit book-walk VWAP as a **fill price**, and the scanner /
  Risk Engine net R:R cost terms (fee bps, slippage bps, and spread/2). During the window,
  fills go at the mid (or last if only one side is quoted). A stop still fills at
  `min(stop, bar open)` if the bar gaps through, but with no extra slip or book impact.
  A take-profit still fills at `max(target, bar open)`, with no maker slip.
- **What stays on (not cost terms):**
  - D107 liquidity size caps: book-walk + 0.05% of 24h turnover (`order_cap` / `crypto_cap`).
    These only shrink size; they do not change the fill price during the window.
  - Scanner safety rejects in `liquidity_assessment`: crypto spread above
    `crypto_max_spread_bps`, depth within 0.5% below `crypto_min_depth_usd_05`, missing
    order book, and the stock min-price / min-volume cuts.
- **Shadow accounting:** every waived fill stores `slippage_usd = 0` (charged) plus
  `gross_slippage_usd` (would-be walk/slip vs mid) and `slippage_waived = 1`. Positions
  keep the same pair of columns. Fees continue to use the D109 `gross_fee_usd` /
  `fees_waived` columns.
- **Dashboard:** Home note "Test bez poplatků a skluzu do ne 29.11 18:00" with three P&L
  numbers for waived window trades: ideal (no fees, no slippage), with slippage, and with
  slippage + fees. Hidden automatically after the deadline (export time and in the browser).
  Filter wording during the window says the skip is "even with fees and slippage off for
  this test", not "after fees" or "after slippage/spread".
- **Reverse:** originally after 29.11 18:00; **extended by D111** to Mon 30.11 18:00. To end the
  test early, delete or move `fees.disabled_until` (or set `disable_slippage: false`) in `config/default.yaml`.
  Leave the new DB columns: they are harmless when costs are on.
- **Tests:** `tests/test_d110.py` (and wording/label updates in `tests/test_d109.py`,
  `tests/test_plain.py`).

## D111 — resume after BTC bar-boundary halt; delay SAFE STATE; extend fee window (2026-11-29)
- **Trigger:** Sun 29.11 06:15:01 Europe/Prague the bot entered SAFE STATE and stayed paused
  (dashboard: "Paused for safety"). Reason: `invalid candles from binance for BTC-USD`:
  the 05:00 UTC (06:00 Prague) 15-minute bar was still flagged incomplete while a later bar
  was already in the series ("incomplete candle is not the last one"). BTC-USD is a core
  symbol, so one bad Binance series halted everything, even though Coinbase was fine.
  The atlas workflow kept running green and publishing the dashboard, but scans stopped.
  This is the same class of false halt as D98 (26.11) and the 27.11 Alpaca empty-quote
  pause: it does not clear itself. Kubiqq approved an explicit resume at 16:23 Prague
  (`ops/resume.txt` id `2026-11-29-binance-btc-incomplete-bar`).
- **Guard (data quality):** a transient bar-boundary glitch is repaired first — completeness
  is retagged against the effective as-of, and a premature next bar is dropped. A single bad
  source is skipped (the working fallback is used). If a core symbol still has no usable
  source, it is quarantined for that cycle (the D98 per-symbol skip, now also for core
  symbols) and retried on the next scan. SAFE STATE is raised only if the same core symbol
  fails `invalid_data_halt_scans` (5) consecutive scans (~2.5 min at a 30s cycle), or if
  two or more core symbols fail inside a 120s window. Genuine persistent bad data still
  pauses the bot. Quote-level core halts and unexpected engine exceptions are unchanged.
  Strikes live in `system_state.data_quality_strikes` and reset when a symbol fetches cleanly.
- **Test window:** the D109/D110 fee+slippage-off window is extended to
  `fees.disabled_until: 2026-11-30T18:00:00+01:00` (Mon 30.11 18:00 Europe/Prague). The Home
  note becomes "Test bez poplatků a skluzu do po 30.11 18:00" and still auto-hides after
  the deadline. Fees and slippage resume at 18:00 sharp on Monday.
- **Tests:** `tests/test_d111.py` (including a replay of the 06:15 BTC-USD glitch that must
  not halt), plus updated expectations in `tests/test_engine.py`, `tests/test_d109.py`,
  `tests/test_d110.py`.

## D112 — news ingest still runs after D109 defaulted the scanner clock (2026-11-29)
- **Trigger:** diagnosing zero main-ledger trades after the D109/D110 fee+slippage test, the
  last `news_ingest_runs` row was Sat 28.11 18:47 Europe/Prague — the same minute the D109
  follow-up landed. After 60 minutes the news engine went stale, so news and sentiment
  scored `None` and every setup that otherwise passed R:R, spread and depth was marked
  `incomplete` and never reached the Risk Engine.
- **Cause:** the D109 follow-up (`81c0db6`) started `Scanner.run` with
  `now = now or datetime.now(timezone.utc)` so fee-waiver costs used a real clock, but left
  the ingest gate as `if now is None and self.news.needs_refresh()`. After that line, `now`
  is never `None`, so live scans never ingested again.
- **Fix:** ingest when `needs_refresh(now)` is true, and pass `now` into `ingest(now)` as
  the timestamp. Callers that omit `now` still get a defaulted wall clock (D109). No change
  to `min_score_to_trade`, spread/depth gates, the fee window, or any other filter.
- **Reverse:** restore the `if now is None and ...` guard (not recommended; news would go
  stale again whenever a clock is passed in).
- **Tests:** `tests/test_d112.py`.

## D113 — min score 60; scanner does not reject thin depth (2026-11-29)
- **Request:** after the D112 diagnosis of zero main-ledger trades, Kubiqq approved two
  production-config changes (nothing else: resistance cap, R:R floor, stocks watch-only,
  and the D109/D110 fee window stay as they are).
- **Min score:** `scoring.min_score_to_trade` in `config/default.yaml` (and the matching
  pydantic default) is 60, the old spec floor (was 70). With news weight 40 % and a typical
  quant score of 50, a no-news technical crypto setup tops out at 68.5, so 70 was
  unreachable. Forward-test min score was already 60 and is unchanged.
- **Scanner liquidity:** a crypto book thinner than `crypto_min_depth_usd_05` ($50k within
  0.5%) is no longer a scanner reject. The depth figure still lowers the liquidity
  component score. The Risk Engine keeps the D106/D107 size shrink (Bybit book-walk +
  0.05% of 24h turnover, else 1% of bar volume). The hard spread cap is 20 bps (was 10);
  a missing order book is still rejected.
- **Reverse:** set `scoring.min_score_to_trade` back to 70 and `scanner.crypto_max_spread_bps`
  back to 10, and restore the depth-below-$50k append in `liquidity_assessment`.
- **Tests:** `tests/test_d113.py`, plus updated expectations in `tests/test_config.py`,
  `tests/test_d110.py`, `tests/test_strategies.py`, `tests/test_trade_management.py`.

## D114 — paper backfill of setups missed since Sat 18:46 (2026-11-29)
- **Request:** Kubiqq asked to "spočítej všechno" — apply the counterfactual paper
  backfill to the live paper ledger so the dashboard shows P&L, the equity curve and
  stats. Not a live broker order. Window is every setup since Sat 28.11 18:46 Prague
  that was killed only by the D109 news-ingest bug, plus those the D113 rules
  (min score 60, scanner no longer rejects thin depth, hard spread cap 20 bps) would
  have passed.
- **What was written:** five `sr_breakout` paper trades (all news-bug incompletes that
  cleared min score 60 and eligibility at signal time). Zero depth/spread-only names
  also cleared min score 60 (best leftover was SEI `liquidity_change` at 57.83).
  Four more Sunday 19:35 setups (SOL, XRP, ZEC, NEAR) were blocked by the max-2
  position cap and were not written as trades. Daily 9% stop was not hit.
- **Simulation:** recorded entry/stop/target; exits on subsequent complete 15m
  Coinbase bars (stop before target in the same bar); D108 sizing (3% risk, max 2,
  9% daily stop, shrink to known 0.5% book depth); D99 adaptive leverage (not naive
  100x — ZEC ~32x so the ATR stop sits before liquidation). Fees and slippage waived
  in the ledger (D109/D110 window until Mon 30.11 18:00 Prague). A with-costs shadow
  (5.5 bps taker + 3 bps slip each side) is recorded only in the D114 event/report,
  not in position P&L.
- **Results (window rules):** HYPE-USD TP +1.333R +$55.79; ZEC-USD SL −1.000R −$41.84;
  BTC-USD SL −1.000R −$42.26; ETH-USD SL −1.000R −$42.26; ZEC-USD SL −1.000R −$40.99.
  Realized −$111.57 (1 win / 4 losses, avg −0.533R). Equity $1,394.80 → $1,283.22.
  With-costs shadow −$148.38. Sunday (`America/New_York`) day-start equity stays
  $1,394.80. Equity-cycle snapshots from the first fill onward were updated in place
  so the dashboard curve follows the path (the snapshots table is append-only for
  DELETE; existing cycle rows were corrected, then a final "D114 backfill complete"
  snapshot was appended). Rows are labeled `reason=D114 backfill` / order reasons /
  `system_events.event_type=d114_backfill`.
- **Honesty:** this is a counterfactual paper backfill, not something the live loop
  actually traded at the time. `sr_breakout` was later demoted (Sun 20:28 Prague,
  shadow PF 0.65). Exits are 15m resolution. The live loop was paused only long
  enough to land this commit on `state` (chained run cancelled before ledger restore)
  and then restarted so the dashboard republishes.
- **Reverse:** these five closed paper positions and their fills stay in the append-only
  ledger; do not delete them. A later correction would be a new dated system event,
  not a rewrite of fills.

## D115 — main ledger only trades strategies with a proven positive shadow record (2026-11-29)
- **Request:** Kubiqq approved strategy gating (point 1): the main account should trade only
  strategies with a proven positive shadow record; losers stay shadow-only and are re-promoted
  automatically when the record improves. Ship only if it improves expectancy without killing
  trade count entirely. Unify with existing D91/D104 rather than adding a third status system.
  Exclude D114 backfill rows from stats.
- **Unification:** D91 promotion/demotion is now the single live gate. Defaults (and lower
  bounds) move from 30 trades / PF 1.3 / demote at PF < 1.0 to: promote when the last 20
  closed shadow trades have PF > 1.1, expectancy > 0 R after costs, and max DD still <= 5%
  of starting equity; demote when that window's PF <= 1.1 **or** avg R <= 0. `live_ok()` is
  re-read at risk time from the shadow book (not the status log alone). D104 pause / half-size
  / resume on the main ledger is unchanged, except it now ignores D114 backfill rows (identified
  by `simulated_fills.assumptions` / `risk_evaluations.reason` containing "D114 backfill";
  `system_events.event_type=d114_backfill`). Weekly auto-revert uses the same exclusion.
- **D96 hole closed:** `paper_trade_unvalidated` (scalp overlay) no longer grants main-ledger
  entries to unvalidated strategies. They only get `shadow_promoted` when `live_ok()` is true.
  Configured forward-test strategies (`news_momentum`, D93) still have their own paper-test
  path. Backtest-`validated` strategies are unchanged. Manual trades can still waive the check.
- **Walk-forward on the shadow book** (492 closed trades, gate judged only on trades closed
  before each entry; D114 is main-ledger only and was not in this sample):
  - All strategies (ungated, recorded): n=492, PF 0.786, avg R −0.154, max DD $898.55.
  - All strategies (fees+slippage forced on): n=492, PF 0.611, avg R −0.192, max DD $1,128.55.
  - D91 eligible-at-entry as actually logged: n=87, PF 0.804, avg R −0.071 (fees-on: PF 0.594,
    avg R −0.161, max DD $615).
  - **D115 gate 20 / PF>1.1 / avg R>0 (shipped):** n=109, PF 0.850, avg R −0.046, max DD $503.68
    (fees-on: n=103, PF 0.676, avg R −0.110, max DD $571). Better PF, avg R and drawdown than
    ungated and than D91-at-entry; trade count drops but is not killed.
  - Alternatives tried: 20 / PF>1.0 (n=117, slightly more trades, slightly worse fees-on
    expectancy); 20 / PF>1.2 and 30 / PF>1.1 were no better.
  - Snapshot now (fees-on last 20): only crypto `volume_expansion` is live (PF 1.69, avg R
    +0.10). `sr_breakout`, `momentum_breakout` and `liquidity_change` fail the gate (as does
    `volatility_expansion` on the last 20). A "only volume_expansion, always" oracle on all
    36 of its shadow trades is still the unique clearly positive bucket (PF 1.76 / +0.22 R
    recorded; fees-on PF 1.52 / +0.20 R).
- **Honesty:** the rolling gate still lags; walk-forward expectancy is improved but still
  slightly negative because strategies that *looked* good for 20 trades (including
  `sr_breakout`) later deteriorated. D114's five `sr_breakout` paper trades would have
  *passed* this gate at their open (shadow PF was 1.53–3.06) — they are excluded from
  learning stats but remain in the equity ledger.
- **Dashboard:** strategy cards show Live vs Shadow, window PF and avg R. Copy describes
  the D115 gate.
- **Tests:** `tests/test_d115.py`, plus updated D91 tests in `tests/test_shadow.py`.
- **Reverse:** restore `shadow_min_trades` / `shadow_window` / `shadow_promote_pf` /
  `shadow_demote_pf` to 30 / 30 / 1.3 / 1.0 and the D96 `paper_trade_unvalidated` →
  `forward_test` branch in `app/quant/engine.py`.

## D116 — 50% partial take-profit at +1 R; breakeven stays at +1.0 R (2026-11-29)
- **Request:** Kubiqq approved smarter exits (point 2): move the stop to breakeven once
  price reaches +0.5 R (test 0.5 vs 0.75 vs 1.0 R), optional partial take-profit (e.g. 50%
  at +1 R, rest at the target / trail). Compare vs the current fixed stop/target on history,
  including with fees+slippage on (the test-window waiver ends Mon 30.11 18:00 Prague). Ship
  only the variant that improves expectancy (avg R, PF, drawdown) without killing trade count.
- **Backtest:** 367 shadow trades opened at/after 2026-11-26 22:00 UTC with a complete 15m
  path in the candle cache. Replayed from the initial stop/target with fees+slippage forced
  on (timestamp after the waiver). Intrabar: if stop and target both touch, the stop wins
  (same as the simulator). Crypto max hold = 2 h (scalp profile). Existing D92 fade /
  resistance / news exits were *not* re-applied in the replay, so this isolates BE / trail /
  partial.
  - Fixed SL/TP only: n=367, PF 0.831, avg R −0.037, max DD $1,759.
  - BE @ 0.50 R, trail @ 1.00 R: PF 0.535, avg R −0.084, max DD $1,344 — worse.
  - BE @ 0.75 R, trail @ 1.25 R: PF 0.581, avg R −0.094, max DD $1,384 — worse.
  - BE @ 1.00 R, trail @ 1.50 R (current D92): PF 0.608, avg R −0.088, max DD $1,437 — worst
    of the "no partial" set after fixed, and worse than fixed on expectancy.
  - BE @ 1.00 R + 50% at +1 R: PF 0.753, avg R −0.023, max DD $1,256 — better than current
    D92 on avg R, PF and drawdown.
  - **Fixed SL/TP + 50% at +1 R (best expectancy):** PF 0.858, avg R +0.003, max DD $1,418.
    The only replay with non-negative avg R. Same trade count (exits change, entries do not).
  The D115-gated subset (n=103) ranked the same: earlier BE hurt; partial helped; fixed +
  50% at +1 R had the best PnL / drawdown compromise (avg R −0.110, PF 0.822, DD $671 vs
  current D92 replay avg R −0.251, PF 0.515, DD $754).
- **What shipped:** take 50% off at +1 R (maker limit, same fill as the take-profit), once
  per position, remainder keeps the original target and the existing D92 stop rules.
  **Breakeven stays at +1.0 R** (and the trail at +1.5 R). 0.5 R and 0.75 R lost the test,
  so they were not shipped. D92 BE was left in place rather than removed: disabling it plus
  partial was slightly better in this isolated replay, but the live loop also runs D92's
  other exit rules, and removing an existing stop-to-entry rule was not required to get a
  clear improvement (partial + current BE already beats current D92 on avg R, PF and DD).
- **Implementation:** quantity may only decrease (DB trigger; adding / averaging is still
  forbidden). Partial PnL is booked on the open row (`realized_partial_usd`) and included
  in the ledger's realized total and in the final close's R (vs original planned risk).
  Same code path on the shadow ledger. Alpaca PAPER is not reduced on the partial (crypto
  / fractional entries have no live legs; the internal ledger stays the source of truth
  and the final close still mirrors a flatten).
- **Hotfix:** migration 0017 must only backfill `original_*` on *open* rows. Closed
  shadow positions are immutable (0009 trigger); the first production apply of the
  all-row UPDATE aborted every atlas cycle (`IntegrityError`) and blocked dashboard
  publish. 0017 was never recorded (transaction rolled back).
- **Dashboard:** open positions show "Took 50% at +1R" and "Stop moved to entry" when those
  adjustments apply.
- **Tests:** `tests/test_d116.py`, plus the quantity-decrease case in
  `tests/test_trade_management.py`.
- **Reverse:** set `Rules.partial_enabled = False` (or remove the partial action) and
  restore `trg_pos_no_adding` to reject any quantity change.

## D117 — dashboard labels unproven scanner-passes as practice only (2026-11-30)

- **Why:** A SKY-USD momentum-breakout setup on Mon 30.11 at 15:34 Prague passed scanner checks (R:R 1.33) and appeared under "Passed all checks" with 0 live trades. That was the D115 live gate working as designed: `momentum_breakout` is shadow-only (last 20 shadow trades PF 0.40, avg R −0.33). The bot recorded a practice shadow trade and did not send a main-ledger order. The card gave no explanation, so it looked like a bug.
- **What shipped:** Cycle cards and scan results now put such a candidate under "Practice only" with: "Passed checks, but this strategy is not proven yet – recorded as practice (shadow) trade only". Live-gate thresholds, risk settings, min score and the fee window are unchanged.
- **Tests:** `test_dashboard_unproven_strategy_is_practice_not_passed_checks` in `tests/test_d115.py`.
- **Reverse:** drop the Shadow branch in `_symbol_result` and the "Practice only" block in `atlas.html`.

## D118 — gzip the state ledger and fail loudly before 100 MB (2026-11-30)

- **Why:** From 15:27 CET the atlas workflow could not push `state`: `var/atlas.sqlite3` had grown to 100.75 MB (GitHub hard limit 100 MB). Every later run restored the last good ledger (`98c7fce`, 15:26 CET), so scans and shadow opens after that were lost. The existing prune step cleared 3-day candle cache and scan summaries but then swallowed errors (`|| echo "prune failed"`), and the raw DB was still stored in git.
- **What shipped:** Scan summaries now clear after 1 day (dashboard only shows 24 h); order-book snapshots older than 3 days are dropped; then VACUUM. Ledger tables (positions, orders, fills, signals, shadow, strategy stats, news, risk journal) are untouched. The state branch now stores `var/atlas.sqlite3.gz` and drops the raw file. Restore accepts gzip (with a raw fallback). `scripts/pack_state.py` and `commit_state.sh` fail the job if the blob is over 90 / 95 MB. Prune failures are no longer ignored.
- **Size on the last good ledger (`98c7fce`):** after prune+VACUUM 69.9 MB raw, 12.8 MB gzip (was 102.8 MB raw).
- **Tests:** `test_retention_clears_old_scan_summaries_but_keeps_rows`, `test_pack_state_rejects_oversize_gzip` in `tests/test_d104.py`.
- **Reverse:** restore raw `var/atlas.sqlite3` in `commit_state.sh` / `atlas.yml` and the 3-day summary window.
