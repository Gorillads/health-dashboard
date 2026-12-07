-- Core tables shared by all sources.

CREATE TABLE raw_payload (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,            -- hevy | health_connect | google_health | macrosfirst
    endpoint      TEXT NOT NULL,            -- e.g. 'workouts/events', 'hc:WeightRecord'
    external_id   TEXT NOT NULL DEFAULT '', -- source id when known, '' otherwise
    content_hash  TEXT NOT NULL,            -- sha256 of canonical JSON
    fetched_at    TEXT NOT NULL,            -- ISO 8601 UTC
    payload       TEXT NOT NULL,
    UNIQUE (source, endpoint, external_id, content_hash)
);
CREATE INDEX ix_raw_payload_source_ext ON raw_payload (source, external_id);

CREATE TABLE sync_state (
    source          TEXT PRIMARY KEY,
    cursor          TEXT,                   -- adapter-specific (e.g. last 'since' timestamp)
    last_success_at TEXT,
    last_attempt_at TEXT,
    last_error      TEXT
);

-- One value per (date, metric, source). Which source "wins" is decided by metric_source.
CREATE TABLE daily_metric (
    date        TEXT NOT NULL,              -- local date YYYY-MM-DD (Europe/Copenhagen)
    metric      TEXT NOT NULL,              -- e.g. weight_kg, steps, kcal_in, protein_g
    source      TEXT NOT NULL,
    value       REAL NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (date, metric, source)
);

CREATE TABLE metric_source (
    metric  TEXT PRIMARY KEY,
    source  TEXT NOT NULL
);

-- Source of truth per metric, as agreed in the plan. Change here, not in code.
INSERT INTO metric_source (metric, source) VALUES
    ('weight_kg',        'health_connect'),
    ('kcal_in',          'health_connect'),
    ('protein_g',        'health_connect'),
    ('carbs_g',          'health_connect'),
    ('fat_g',            'health_connect'),
    ('steps',            'google_health'),
    ('active_kcal',      'google_health'),
    ('resting_hr',       'google_health'),
    ('sleep_min',        'google_health');

-- Resolved view: only the winning source per metric.
CREATE VIEW daily_metric_resolved AS
SELECT d.date, d.metric, d.value, d.source
FROM daily_metric d
JOIN metric_source s ON s.metric = d.metric AND s.source = d.source;
