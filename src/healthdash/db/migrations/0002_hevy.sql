-- Hevy: workouts, exercises, sets, exercise templates, routines; generic body measurements.

CREATE TABLE workout (
    id           TEXT PRIMARY KEY,
    source       TEXT NOT NULL DEFAULT 'hevy',
    title        TEXT,
    routine_id   TEXT,
    description  TEXT,
    start_time   TEXT NOT NULL,            -- UTC ISO
    end_time     TEXT,
    local_date   TEXT NOT NULL,            -- YYYY-MM-DD in the configured timezone
    updated_at   TEXT NOT NULL,            -- from the source; newer wins
    created_at   TEXT
);
CREATE INDEX ix_workout_local_date ON workout (local_date);

CREATE TABLE workout_exercise (
    workout_id            TEXT NOT NULL REFERENCES workout (id) ON DELETE CASCADE,
    idx                   INTEGER NOT NULL,
    title                 TEXT,
    exercise_template_id  TEXT,
    superset_id           INTEGER,
    notes                 TEXT,
    PRIMARY KEY (workout_id, idx)
);
CREATE INDEX ix_workout_exercise_template ON workout_exercise (exercise_template_id);

CREATE TABLE workout_set (
    workout_id     TEXT NOT NULL,
    exercise_idx   INTEGER NOT NULL,
    idx            INTEGER NOT NULL,
    set_type       TEXT NOT NULL,          -- normal | warmup | dropset | failure
    weight_kg      REAL,
    reps           REAL,
    distance_m     REAL,
    duration_s     REAL,
    rpe            REAL,
    custom_metric  REAL,
    PRIMARY KEY (workout_id, exercise_idx, idx),
    FOREIGN KEY (workout_id, exercise_idx)
        REFERENCES workout_exercise (workout_id, idx) ON DELETE CASCADE
);

CREATE TABLE exercise_template (
    id                 TEXT PRIMARY KEY,
    title              TEXT,
    type               TEXT,
    primary_muscle     TEXT,
    secondary_muscles  TEXT NOT NULL DEFAULT '[]',   -- JSON array
    equipment          TEXT,
    is_custom          INTEGER NOT NULL DEFAULT 0,
    fetched_at         TEXT NOT NULL
);

-- Your corrections, e.g. for custom exercises. Wins over exercise_template.
CREATE TABLE muscle_map_override (
    exercise_template_id  TEXT PRIMARY KEY,
    primary_muscle        TEXT NOT NULL,
    secondary_muscles     TEXT NOT NULL DEFAULT '[]',
    note                  TEXT
);

CREATE VIEW exercise_muscles AS
SELECT t.id AS exercise_template_id, t.title,
       COALESCE(o.primary_muscle, t.primary_muscle)       AS primary_muscle,
       COALESCE(o.secondary_muscles, t.secondary_muscles) AS secondary_muscles,
       o.exercise_template_id IS NOT NULL                 AS overridden
FROM exercise_template t
LEFT JOIN muscle_map_override o ON o.exercise_template_id = t.id;

CREATE TABLE routine (
    id              TEXT PRIMARY KEY,
    title           TEXT,
    folder_id       INTEGER,
    updated_at      TEXT,
    created_at      TEXT,
    exercise_count  INTEGER
);

CREATE TABLE body_measurement (
    date        TEXT NOT NULL,
    type        TEXT NOT NULL,              -- weight_kg, waist_cm, fat_percent, ...
    source      TEXT NOT NULL,
    value       REAL NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (date, type, source)
);
