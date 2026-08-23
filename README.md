# ◉ AI-Native Observability & Root Cause Analysis Platform

**Self-hosted observability that answers "why did it break?"** — the platform ingests
logs, metrics and traces via OpenTelemetry, stores them in ClickHouse, detects
anomalies with deterministic statistics, and uses a **local LLM** (Ollama, any
OpenAI-compatible endpoint) to produce evidence-backed root cause analysis —
with **measured accuracy** on a fault-injection benchmark.

```
OpenTelemetry ─► Redpanda ─► ClickHouse ─► z-score/EWMA detector ─► LLM RCA engine
     logs · metrics · traces         ReplacingMergeTree      evidence-anchored JSON incidents
```

## Why this is not "another LLM wrapper"

| Design rule | How it is enforced |
|---|---|
| **Numbers never come from the LLM** | Every figure in an incident is computed from ClickHouse (`MetricsSnapshot`, filled by code). The model returns reasoning, categories, propagation — not measurements. |
| **Evidence cannot be fabricated** | Facts enter the prompt as `[E1]…[En]` records; the model replies with `evidence_ids`, and the engine attaches only ids that exist. Invented refs are dropped. |
| **Detection is math, not vibes** | z-score / EWMA over per-minute aggregates trigger analysis event-driven — no cron-spamming an LLM at healthy systems. |
| **Remediation is human-in-the-loop** | The LLM *proposes* an action (e.g. `kubectl rollout undo`); the platform never touches infrastructure itself. |
| **Claims are measured** | A fault-injection benchmark with ground truth scores root-service and cause-category accuracy per scenario ([docs/BENCHMARK.md](docs/BENCHMARK.md)). |

## What's inside

- **4 demo microservices** (`order → payment → inventory / auth`) + a load generator, emitting realistic correlated failures (stack traces, latency cascades, CPU burn, memory leaks).
- **Streaming pipeline**: OTel Collector → Redpanda (Kafka API) → ingestion workers → ClickHouse. At-least-once delivery made idempotent with `ReplacingMergeTree(record_hash)`.
- **Log compression with Drain3**: a million lines collapse into hundreds of templates — that's how a 7B model gets a useful context.
- **RCA engine**: priority-based token budget, few-shot structured output (JSON-validated with corrective retry), propagation chains, postmortem generation (Google SRE style).
- **Chaos orchestrator**: 7 scenarios incl. toxiproxy network latency and "bad deploy" (with a change event so the engine can blame the release).
- **React UI**: incident list & detail (evidence cards, deterministic impact table), live Service Map (edges inferred from real spans), per-service charts (Plotly), chat, one-click fault injection.
- **Deployable**: `docker compose up` for local, k3d manifests under `deploy/k8s`.

## Quickstart

Requirements: Docker with Compose v2, ~8 GB RAM free (more if you run the LLM locally), 15 GB disk.

```bash
cp .env.example .env          # defaults work out of the box
make up                       # build & start everything (docker compose -f docker/docker-compose.yml up -d --build)

docker compose -f docker/docker-compose.yml logs -f ollama-init   # first run: ~4.7 GB model download
make doctor                   # verify every component (needs `pip install -e .` on the host)
```

Open **http://localhost:8080** — then pick a scenario in the top bar and press
**Inject failure**. Within 1–3 minutes the detector fires, the engine analyses,
and an incident appears with root cause, evidence and a postmortem.

CLI equivalent of the whole loop:

```bash
make rca s=payment            # one-shot analysis, prints incident + postmortem
```

## The benchmark (the honest part)

```bash
make benchmark                # full run: 7 scenarios × ~15 min
docker compose -f docker/docker-compose.yml --profile tools run --rm \
    benchmark python -m runner --quick          # 2-minute injections
```

Each scenario injects a fault with a **known** root cause (CPU starvation,
memory leak, network latency cascade, buggy deploy, …), waits for the
automatic detector → engine loop, and scores the produced incident:

- `root_ok` — did `incident.root_service` match ground truth?
- `category_ok` — did the cause category match?
- `detected` — did the *automatic* pipeline react without help?
- `propagation_ok` — are the expected victims named in the chain?

Output: `benchmark/runs/<timestamp>/report.md` + `summary.json` with the headline
`accuracy = passed / total`. Methodology and failure modes: [docs/BENCHMARK.md](docs/BENCHMARK.md).

## Architecture

```
[demo services: order/payment/inventory/auth]  ──(load: traffic)──►
        │  OTLP (logs, metrics, traces)
        ▼
[OpenTelemetry Collector] ──► [Redpanda]          (buffer; Kafka API)
        │ topics otel_logs / otel_metrics / otel_traces
        ▼
[ingestion workers x3]  logs: Drain3 template mining at ingest time
        ▼
[ClickHouse]            logs · log_templates · metrics · spans · incidents
        │                            ▲
        │ per-minute aggregates      │ evidence queries
        ▼                            │
[anomaly detector] ── trigger ──► [RCA engine]  ──► incidents + postmortems
   z-score / EWMA                  context builder (token budget)
                                   LLM via OpenAI-compatible API (Ollama/vLLM/…)
        │
        ▼
[API] ◄── [React UI: incidents · service map · charts · chat · chaos]
        ▲
[chaos orchestrator] ── toxiproxy / admin APIs ──► demo services
```

Deep dive (component contracts, delivery semantics, anti-hallucination
mechanics): [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

```
rca_common/             shared library: config, CH/Kafka/LLM clients, schemas,
                        Drain3 facade, detection math, token budget, migrations
services/generators/    demo microservices (one codebase, 4 roles) + traffic
services/ingestion/     Kafka → ClickHouse workers (OTLP decode, Drain3)
services/anomaly_detector/   statistical detection + RCA triggering
services/rca_engine/    context assembly, prompts, chat, postmortem
services/chaos_orchestrator/ fault injection (scenarios + toxiproxy)
services/api/           frontend-facing REST API
benchmark/              scenario YAMLs + runner + evaluation + reports
frontend/               React + Vite + TS + Plotly + Cytoscape
db/migrations/          ClickHouse DDL (idempotent)
docker/                 compose stack + OTel Collector config
deploy/                 Dockerfiles + k3d manifests
docs/                   architecture, demo script, benchmark methodology
```

## Configuration

Everything is environment-driven (`.env`, see `.env.example`). The important knobs:

| Variable | Default | Meaning |
|---|---|---|
| `LLM_BASE_URL` | `http://localhost:11434/v1` | Any OpenAI-compatible endpoint (Ollama, vLLM, LM Studio, cloud) |
| `LLM_MODEL` | `qwen2.5:7b-instruct` | Swap to `:14b` or a cloud model — the benchmark then tells you if it helped |
| `RCA_CONTEXT_TOKEN_BUDGET` | `8000` | Approximate token budget for the assembled context |
| `DETECTOR_Z_THRESHOLD` | `3.0` | Anomaly sensitivity |
| `TRAFFIC_RPS` | `5` | Demo load level |

## Development

```bash
pip install -e .[dev]
make test        # 43 unit tests over the pure logic (stats, budget, schemas,
                 # template mining, chat parsing, scenario validation, scoring)
make lint        # ruff
cd frontend && npm install && npm run dev   # UI on :5171 → :5173, proxies /api
```

## Positioning vs existing tools

Datadog Bits AI / Grafana Sift are cloud-only; SigNoz/HyperDX give you the
storage but not the RCA brain. This project's niche: **self-hosted telemetry +
local LLM analysis (nothing leaves your infrastructure) + an open accuracy
number instead of marketing claims.**

## License

MIT — see [LICENSE](LICENSE).
