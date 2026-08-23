# Architecture

## Design principles

1. **Deterministic code for numbers, LLM for synthesis.** Statistics detect
   anomalies; ClickHouse queries produce every number an incident shows; the
   LLM explains, categorises and connects. This split is the project's core
   idea — it is what keeps hallucinated metrics out of incident reports.
2. **Evidence-anchored output.** The LLM cannot attach facts, only reference
   them (`evidence_ids` are resolved against the registry the prompt was
   built from).
3. **Event-driven, not cron-driven.** LLM calls happen when the detector
   fires, debounced per service.
4. **Degrade, don't die.** Drain3 optional (regex masker fallback), JSON mode
   optional (prompt-only fallback), chat works without the LLM when a stored
   incident matches, ingestion survives ClickHouse restarts (Kafka buffer).
5. **Human-in-the-loop remediation.** Suggestions only.

## Data flow, component by component

### 1. Demo services (`services/generators`)

One FastAPI codebase, four roles (`SERVICE_ROLE`). Each request: optional
failure-mode injection → fan-out to downstream services (through toxiproxy
proxies) → structured JSON log with trace context. Failure modes
(`errors | slow | leak | cpu`) are toggled at runtime via `/admin/failure` —
this is what the chaos orchestrator drives.

All three telemetry signals flow through the OTel SDK to the collector:
server/client spans, request counters + latency histograms + RSS gauge, and
JSON logs carrying `otelTraceID`/`otelSpanID` (via the logging
instrumentation) so ClickHouse can join logs ↔ traces.

### 2. OTel Collector → Redpanda

The collector batches OTLP and exports **otlp_proto** to three Kafka topics
(`otel_logs`, `otel_metrics`, `otel_traces`). Redpanda is Kafka-API
compatible — the streaming semantics without JVM operations. The broker is a
shock absorber: if ingestion or ClickHouse hiccups, telemetry buffers instead
of disappearing.

### 3. Ingestion workers (`services/ingestion`)

One worker process per signal. Responsibilities:

- decode OTLP protobuf batches into row dicts;
- **logs**: Drain3 template mining with a persisted state file →
  `logs.template_id` + `log_templates` table;
- **metrics**: gauges/sums pass through; histograms become
  `<name>_count` / `<name>_sum` / `<name>_p95` (bucket interpolation);
- insert in batches (2 s / 500 rows), commit Kafka offsets **only after** a
  successful insert.

**Idempotency:** each row gets a `record_hash` (sha1 of its identity fields);
tables are `ReplacingMergeTree` keyed with that hash — a redelivered batch
converges to a single copy. Net effect: at-least-once delivery with
effectively-once storage.

### 4. Anomaly detector (`services/anomaly_detector`)

Every 30 s, per service, over the last 20 minutes of per-minute aggregates:

- **p95 latency** — z-score of the last active minute vs the trailing baseline;
- **error rate** — rule-based jump (`recent > max(baseline + 0.15, 0.10)`),
  because z-scores are meaningless on proportions with tiny denominators;
- **memory RSS** — z-score over an EWMA-smoothed series.

Anomalies persist to the `anomalies` table (audit trail) and trigger the RCA
engine unless a recent incident exists for that service (debounce).

### 5. RCA engine (`services/rca_engine`)

The analysis pipeline in order:

1. **Snapshot** — deterministic stats for the target, its baseline window
   (the equally-sized window before) and all graph neighbours.
2. **Context assembly** (`context.py`) — sections with priorities:
   anomalies (E-refs) → service statistics → error templates (top clusters with
   counts) → worst traces with span breakdowns → recent deploy/config events →
   topology. The token budget (`rca_common/budget.py`) keeps high-priority
   sections whole and trims low-priority ones line-by-line.
3. **LLM call** (`rca_common/llm.py`) — any OpenAI-compatible endpoint; JSON
   mode requested when supported; parse failures trigger one corrective retry
   with the error fed back.
4. **Validation** — the payload must match `LLMResult` (pydantic). Schema
   violations get one retry as well.
5. **Assembly** — evidence ids resolved against the registry (unknown refs
   dropped), propagation filtered to real services, category normalised onto
   the taxonomy, numbers filled from the snapshot. Postmortem rendered.

Every run is recorded in `rca_runs` (prompt version, model, context size,
latency, error) — the substrate for honest A/B comparisons of prompts/models.

### 6. Chaos orchestrator (`services/chaos_orchestrator`)

Loads the same scenario YAMLs the benchmark uses, exposes
`POST /scenarios/{name}/start|stop`, applies faults through three primitives:
generator admin endpoints (errors/slow/leak/cpu), toxiproxy toxics (netlat),
and a `deploy_events` row + error mode (bad_deploy — the change record is
what lets the engine correctly blame a release). Auto-reverts after the
scenario duration.

### 7. API + frontend (`services/api`, `frontend`)

Read models over ClickHouse: incident list/detail, per-service minute
series, service map (edges inferred by joining spans on
`parent_span_id`/`trace_id` — callers→callees from real traffic), anomalies.
Chat and chaos are proxied to their owning services so the UI has one origin.

## Schema decisions (ClickHouse)

- One database for logs/metrics/traces (SigNoz-style) — a single query can
  join a span to its logs to its deploy events.
- `PARTITION BY day`, `ORDER BY (service, timestamp, record_hash)`,
  TTL 30 days (90 for incidents).
- Bloom-filter index on `spans.trace_id` for trace drill-downs despite the
  time-first ordering.
- Materialised views: `mv_errors_per_minute`, `mv_span_stats_per_minute` —
  dashboards and the detector never scan raw tables.

## Known simplifications (deliberate)

- Single-node Redpanda/ClickHouse — this is a demo-scale system; the
  contracts (topics, schemas) are the production-shaped part.
- The service map falls back to the static topology when no spans exist yet.
- Detector thresholds are calibrated for the demo traffic level; a real
  deployment would calibrate per-service (that is a feature TODO, see
  benchmark doc's "iteration workflow").
