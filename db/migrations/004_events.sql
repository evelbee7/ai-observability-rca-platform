-- 004_events.sql — change events (deploys, config edits, scaling).
--
-- Correlating failures with recent changes is the single most valuable RCA
-- signal in real systems ("what changed right before it broke?").

CREATE TABLE IF NOT EXISTS observability.deploy_events
(
    timestamp   DateTime64(3, 'UTC'),
    service     LowCardinality(String),
    version     String,
    kind        LowCardinality(String), -- deploy | config_change | scale
    description String
)
ENGINE = MergeTree
PARTITION BY toYYYYMMDD(timestamp)
ORDER BY (service, timestamp)
TTL toDateTime(timestamp) + INTERVAL 90 DAY;
