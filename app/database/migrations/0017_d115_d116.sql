-- D115/D116: allow quantity to decrease (partial take-profit, never add); track partials.
ALTER TABLE positions ADD COLUMN original_quantity REAL;
UPDATE positions SET original_quantity = quantity WHERE original_quantity IS NULL AND status='open';
ALTER TABLE positions ADD COLUMN original_planned_risk_usd REAL;
UPDATE positions SET original_planned_risk_usd = planned_risk_usd WHERE original_planned_risk_usd IS NULL AND status='open';
ALTER TABLE positions ADD COLUMN realized_partial_usd REAL NOT NULL DEFAULT 0;
ALTER TABLE positions ADD COLUMN partial_qty REAL NOT NULL DEFAULT 0;
ALTER TABLE positions ADD COLUMN partial_ts TEXT;

ALTER TABLE shadow_positions ADD COLUMN original_quantity REAL;
UPDATE shadow_positions SET original_quantity = quantity WHERE original_quantity IS NULL AND status='open';
ALTER TABLE shadow_positions ADD COLUMN original_planned_risk_usd REAL;
UPDATE shadow_positions SET original_planned_risk_usd = planned_risk_usd WHERE original_planned_risk_usd IS NULL AND status='open';
ALTER TABLE shadow_positions ADD COLUMN realized_partial_usd REAL NOT NULL DEFAULT 0;
ALTER TABLE shadow_positions ADD COLUMN partial_qty REAL NOT NULL DEFAULT 0;
ALTER TABLE shadow_positions ADD COLUMN partial_ts TEXT;

DROP TRIGGER IF EXISTS trg_pos_no_adding;
CREATE TRIGGER trg_pos_no_adding BEFORE UPDATE OF quantity ON positions
WHEN NEW.quantity > OLD.quantity
BEGIN SELECT RAISE(ABORT, 'no averaging down / adding to positions'); END;

DROP TRIGGER IF EXISTS trg_shadow_no_adding;
CREATE TRIGGER trg_shadow_no_adding BEFORE UPDATE OF quantity ON shadow_positions
WHEN NEW.quantity > OLD.quantity
BEGIN SELECT RAISE(ABORT, 'no averaging down / adding to positions'); END;
