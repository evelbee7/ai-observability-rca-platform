-- 003_spans.sql — distributed traces.
--
-- Spans are the backbone of Root Cause Analysis: the engine walks
-- service -> trace -> failing span -> logs of that span.
-- The bloom filter index makes trace_id lookups cheap despite the ORDER BY
-- being optimized for time-window scans.

CREATE TABLE IF NOT EXISTS observability.spans
(
    timestamp      DateTime64(3, 'UTC'),
    service        LowCardinality(String),
    trace_id       String,
    span_id        String,
    parent_span_id String,
    span_name      LowCardinality(String),
    duration_ms    Float64,
    status_code    LowCardinality(String), -- UNSET | OK | ERROR
    attributes     Map(String, String),
    record_hash    String,
    INDEX idx_trace trace_id TYPE bloom_filter GRANULARITY 4
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (service, timestamp, record_hash)
TTL toDateTime(timestamp) + INTERVAL 30 DAY;

-- Per-minute rollup used by dashboards and the anomaly detector as a fast
-- alternative to scanning raw spans.
CREATE MATERIALIZED VIEW IF NOT EXISTS observability.mv_span_stats_per_minute
ENGINE = SummingMergeTree
ORDER BY (service, minute)
AS SELECT
    service,
    toStartOfMinute(timestamp) AS minute,
    count()                      AS requests,
    countIf(status_code = 'ERROR') AS errors,
    sum(duration_ms)             AS duration_ms_total
FROM observability.spans
GROUP BY service, minute;
