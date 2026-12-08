-- Google Health (Fitbit / Pixel Watch) is the source of truth for activity and recovery.
-- steps, active_kcal, resting_hr and sleep_min were already assigned in 0001.
INSERT INTO metric_source (metric, source) VALUES
    ('kcal_out', 'google_health'),     -- total calories burned (wearable TDEE)
    ('hrv_ms',   'google_health');     -- daily average HRV (RMSSD)
