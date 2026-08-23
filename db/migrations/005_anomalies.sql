-- 005_anomalies.sql — statistical anomalies detected by the anomaly detector.
--
-- The detector (z-score / EWMA over per-minute aggregates) writes here and
-- uses the same rows as LLM evidence, keeping "why was this flagged"
-- auditable.

CREATE TABLE IF NOT EXISTS observability.anomalies
(
    timestamp   DateTime64(3, 'UTC'),
    service     LowCardinality(String),
    metric_name LowCardinality(String),
    observed    Float64,
    baseline    Float64,
    z_score     Float64,   -- 0 when the check was rule-based (error-rate jump)
    direction   LowCardinality(String) -- up | down
)
ENGINE = MergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (timestamp, service)
TTL toDateTime(timestamp) + INTERVAL 30 DAY;
