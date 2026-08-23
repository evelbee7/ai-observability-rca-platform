# Benchmark methodology

## What is measured

Each scenario injects a fault whose root cause is **known by construction**
(ground truth), then scores what the platform produced:

| Signal | Meaning | How it can fail |
|---|---|---|
| `detected` | The automatic loop (anomaly detector → RCA engine) created an incident during the window, with no help | thresholds too loose; debounce swallowed it; detector interval too long |
| `root_ok` | `incident.root_service` equals the ground-truth service | the model blamed the victim (e.g. `order` for a payment fault) |
| `category_ok` | `incident.cause_category` matches the expected taxonomy entry | confused CPU vs network latency, missed the deploy event |
| `propagation_ok` | Every expected victim appears in the propagation chain | chain reconstructed incompletely |

**Headline metric** — `accuracy = (root_ok AND category_ok) / total`.
**Full-chain** additionally requires `detected` and `propagation_ok`.
Keeping them separate is deliberate: a run where RCA is right but detection
failed tells a completely different story than the reverse.

## Honest-by-construction details

- **The runner never tells the engine what was injected.** The only fallback
  is a direct `POST /analyze` with `trigger=benchmark` when nothing was
  auto-detected — such rows score `detected = FAIL` while still measuring RCA
  quality.
- **No overlap leakage.** Scenarios vary the faulty service and fault type;
  the engine's few-shot examples describe *different* incidents (a rollback
  example for an inventory deploy), never the benchmark scenarios.
- **Prompt version + model travel with every incident.** The report reads
  them back from the incidents actually produced — it cannot claim a config
  that didn't run.
- **Settling windows.** Each scenario stops all chaos first and waits
  (90 s full / 30 s quick) so a previous scenario's decay doesn't contaminate
  the baseline.
- **Failure notes.** Every FAIL row records *what* was wrong (e.g.
  `root_service='order', expected 'payment'`) — reports are for debugging,
  not just scoring.

## Running

```bash
make benchmark          # full: 7 scenarios, ~10-12 min injection each + buffers
# or directly:
docker compose -f docker/docker-compose.yml --profile tools run --rm benchmark
docker compose -f docker/docker-compose.yml --profile tools run --rm \
    benchmark python -m runner --quick                # 2-min injections
docker compose -f docker/docker-compose.yml --profile tools run --rm \
    benchmark python -m runner --only payment_netlat  # single scenario
```

Outputs land in `benchmark/runs/<timestamp>/`:

- `report.md` — human-readable table + methodology;
- `summary.json` — machine-readable (accuracy, per-scenario results, model,
  prompt version).

The benchmark container sets `DETECTOR_INCIDENT_COOLDOWN_S=120` so that
consecutive scenarios on the same service are not swallowed by the debounce.

## The iteration workflow

This benchmark exists to make prompt/model changes falsifiable:

1. Baseline: run once, note accuracy.
2. Change the prompt (`services/rca_engine/app/prompts.py`) and **bump
   `PROMPT_VERSION`**.
3. Re-run. Diff the reports:

   - accuracy up → keep;
   - accuracy down → revert;
   - new failure modes → read the `notes` column, adjust.

The same loop answers "does a bigger model help?": point `LLM_MODEL` at
`qwen2.5:14b` (or a cloud endpoint), re-run, compare. The answer is a number,
not an opinion.

## Known limitations (be ready to say these out loud)

- **Small N.** Seven scenarios is a smoke-test-scale benchmark, not a
  statistical claim. Treat accuracy deltas of ±1 scenario as noise.
- **Synthetic environment.** Real incidents are messier (multiple concurrent
  causes, humans in the loop, incomplete telemetry). This measures the
  platform on ground it controls — the honest framing is "reliable on known
  failure classes", not "as good as a staff SRE".
- **Threshold coupling.** `detected` depends on detector tuning calibrated to
  the demo traffic level; at much higher/lower RPS you must recalibrate
  (`DETECTOR_Z_THRESHOLD`, error-rate floors).
- **One repeat per scenario per run.** For publication-grade numbers, run 3×
  and aggregate (the runner overwrites per timestamp directory, so vary
  `--out`).
