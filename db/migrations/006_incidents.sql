-- 006_incidents.sql — RCA output and analysis run audit trail.

CREATE TABLE IF NOT EXISTS observability.incidents
(
    id               String,              -- uuid4 hex
    created_at       DateTime64(3, 'UTC'),
    detected_at      DateTime64(3, 'UTC'),
    window_start     DateTime64(3, 'UTC'),
    window_end       DateTime64(3, 'UTC'),
    service          LowCardinality(String),
    root_service     LowCardinality(String) DEFAULT '', -- where the cause originates
    status           LowCardinality(String), -- open | resolved
    root_cause       String,
    cause_category   LowCardinality(String),
    confidence       Float32,             -- 0..1, produced by the LLM
    narrative        String,              -- human-readable summary
    propagation_json String,              -- [{service, effect}]
    evidence_json    String,              -- [{type, ref, excerpt, timestamp}]
    metrics_json     String,              -- deterministic snapshot (no LLM numbers)
    suggested_action String,
    postmortem       String,              -- generated markdown report
    trigger          LowCardinality(String), -- anomaly | chat | manual | benchmark
    prompt_version   LowCardinality(String),
    model            LowCardinality(String),
    latency_ms       UInt32
)
ENGINE = MergeTree
PARTITION BY toYYYYMMDD(created_at)
ORDER BY (created_at, service)
TTL toDateTime(created_at) + INTERVAL 90 DAY;

-- Every LLM invocation is logged with its prompt version and cost profile so
-- prompt changes can be A/B compared honestly in the benchmark.
CREATE TABLE IF NOT EXISTS observability.rca_runs
(
    id             String,
    started_at     DateTime64(3, 'UTC'),
    trigger        LowCardinality(String),
    service        LowCardinality(String),
    prompt_version LowCardinality(String),
    model          LowCardinality(String),
    context_chars  UInt32,
    context_tokens UInt32,               -- estimated (chars/4)
    latency_ms     UInt32,
    success        UInt8,
    error          String,
    incident_id    String
)
ENGINE = MergeTree
PARTITION BY toYYYYMMDD(started_at)
ORDER BY (started_at)
TTL toDateTime(started_at) + INTERVAL 90 DAY;
