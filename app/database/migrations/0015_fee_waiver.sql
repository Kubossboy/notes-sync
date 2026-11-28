-- D109: record would-be fees and tag fills/trades opened while paper fees are waived.
-- simulated_fills is append-only; ADD COLUMN does not rewrite existing rows.
ALTER TABLE simulated_fills ADD COLUMN gross_fee_usd REAL;
ALTER TABLE simulated_fills ADD COLUMN fees_waived INTEGER NOT NULL DEFAULT 0;

ALTER TABLE positions ADD COLUMN gross_fees_usd REAL;
ALTER TABLE positions ADD COLUMN fees_waived INTEGER NOT NULL DEFAULT 0;

ALTER TABLE shadow_positions ADD COLUMN gross_entry_fee_usd REAL;
ALTER TABLE shadow_positions ADD COLUMN fees_waived INTEGER NOT NULL DEFAULT 0;

ALTER TABLE shadow_trades ADD COLUMN gross_fees_usd REAL;
ALTER TABLE shadow_trades ADD COLUMN fees_waived INTEGER NOT NULL DEFAULT 0;
