-- Settings edited in the app. Each row overrides one config.toml value (key "section.name").
-- Removing a row falls back to config.toml. Only keys in healthdash.settings.FIELDS are used.

CREATE TABLE app_setting (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,    -- JSON
    updated_at  TEXT NOT NULL
);
