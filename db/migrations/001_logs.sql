-- 001_logs.sql — application logs with Drain3 template ids.
--
-- ReplacingMergeTree keyed on record_hash gives idempotency: Kafka redelivers
-- after a worker crash produce identical hashes and ClickHouse keeps one copy.
-- The RCA engine reads templates for compression; mv_errors_per_minute feeds
-- dashboards without scanning raw logs.

CREATE TABLE IF NOT EXISTS observability.logs
(
    timestamp    DateTime64(3, 'UTC'),
    service      LowCardinality(String),
    severity     LowCardinality(String), -- DEBUG | INFO | WARN | ERROR
    trace_id     String,
    span_id      String,
    body         String,
    template_id  String,                 -- Drain3 cluster id, '' if unknown
    attributes   Map(String, String),
    record_hash  String
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (service, timestamp, record_hash)
TTL toDateTime(timestamp) + INTERVAL 30 DAY;

CREATE TABLE IF NOT EXISTS observability.log_templates
(
    service     LowCardinality(String),
    template_id String,
    template    String,   -- masked template, e.g. "user <NUM> failed to pay <NUM> usd"
    sample      String,   -- one representative raw message
    first_seen  DateTime64(3, 'UTC'),
    last_seen   DateTime64(3, 'UTC')
)
ENGINE = ReplacingMergeTree(last_seen)
ORDER BY (service, template_id);

CREATE MATERIALIZED VIEW IF NOT EXISTS observability.mv_errors_per_minute
ENGINE = SummingMergeTree
ORDER BY (service, minute)
AS SELECT
    service,
    toStartOfMinute(timestamp) AS minute,
    count() AS errors
FROM observability.logs
WHERE severity = 'ERROR'
GROUP BY service, minute;
