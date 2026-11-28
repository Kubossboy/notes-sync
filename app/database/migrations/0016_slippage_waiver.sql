-- D110: would-be slippage stored even when the window waives modeled slippage / book-walk fill.
-- simulated_fills is append-only; ADD COLUMN does not rewrite existing rows.
ALTER TABLE simulated_fills ADD COLUMN gross_slippage_usd REAL;
ALTER TABLE simulated_fills ADD COLUMN slippage_waived INTEGER NOT NULL DEFAULT 0;

ALTER TABLE positions ADD COLUMN gross_slippage_usd REAL;
ALTER TABLE positions ADD COLUMN slippage_waived INTEGER NOT NULL DEFAULT 0;

ALTER TABLE shadow_positions ADD COLUMN slippage_waived INTEGER NOT NULL DEFAULT 0;
ALTER TABLE shadow_trades ADD COLUMN gross_slippage_usd REAL;
ALTER TABLE shadow_trades ADD COLUMN slippage_waived INTEGER NOT NULL DEFAULT 0;
