-- MacrosFirst API is the source of truth for intake, targets, bodyweight and its own
-- expenditure estimate (replaces Health Connect for these metrics).

UPDATE metric_source SET source = 'macrosfirst'
WHERE metric IN ('weight_kg', 'kcal_in', 'protein_g', 'carbs_g', 'fat_g');

INSERT INTO metric_source (metric, source) VALUES
    ('fiber_g',          'macrosfirst'),
    ('water_ml',         'macrosfirst'),
    ('kcal_target',      'macrosfirst'),
    ('protein_target_g', 'macrosfirst'),
    ('carbs_target_g',   'macrosfirst'),
    ('fat_target_g',     'macrosfirst'),
    ('expenditure_kcal', 'macrosfirst');

-- Latest Nutritional Plan (one row). History stays in raw_payload.
CREATE TABLE nutrition_plan (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),
    source              TEXT NOT NULL,
    mode                TEXT,              -- autopilot | copilot | manual
    weight_goal         TEXT,              -- gain | lose | maintain
    start_date          TEXT,
    start_weight_kg     REAL,
    target_weight_kg    REAL,
    weekly_rate_pct     REAL,              -- % bodyweight per week
    next_check_in_date  TEXT,
    schedule            TEXT NOT NULL,     -- JSON: mon..sun -> targets
    fetched_at          TEXT NOT NULL
);
