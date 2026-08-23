-- 002_metrics.sql — numeric telemetry (gauges, counters, histogram rollups).
--
-- Ingestion workers translate OTLP histograms into _count / _sum / _p95
-- series so all downstream consumers work with plain (name, value) rows.

CREATE TABLE IF NOT EXISTS observability.metrics
(
    timestamp   DateTime64(3, 'UTC'),
    service     LowCardinality(String),
    metric_name LowCardinality(String),
    value       Float64,
    labels      Map(String, String),
    record_hash String
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (service, metric_name, timestamp, record_hash)
TTL toDateTime(timestamp) + INTERVAL 30 DAY;
