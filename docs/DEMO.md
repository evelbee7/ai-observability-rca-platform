# The 5-minute demo script

A complete walkthrough — from a healthy system to a root-caused incident with
a postmortem — suitable for a live presentation or a screen recording.

## Prep (once)

```bash
cp .env.example .env
make up
docker compose -f docker/docker-compose.yml logs -f ollama-init   # wait for the model pull
make doctor                                                        # everything OK?
```

Open http://localhost:8080. You should see: no incidents, a green service map
(after a few minutes of traffic), flat charts on `/services/payment`.

## The demo

**1. Show the healthy system (30 s).**
Service Map: edges `order → payment/inventory/auth` and `payment → auth`
appear from real spans within a couple of minutes of traffic. Click a node —
flat latency, ~0% errors.

**2. Break it (10 s).**
Top bar → pick `payment_netlat` → **Inject failure**. This adds 1.5 s of
network latency between `order` and `payment` through toxiproxy. (No service
restarts — that's the point of the proxy wiring.)

**3. Watch it burn (1–2 min).**
- `/services/order`: p95 latency climbs ~1.5 s, error rate rises as calls time
  out — **order looks like the victim it is**.
- `/services/payment`: latency also up (network is on the path), errors low.
- Incidents page: the detector fires (usually within 60–90 s for latency).

**4. The payoff: the incident (30 s).**
Open the incident:
- **Root cause**: names the network path to payment — not order, which merely
  observed the timeouts.
- **Root service badge**: `payment`; **category**: `network_latency`.
- **Impact table**: measured numbers (error rate window vs baseline, p95
  before/during) — all from ClickHouse, none from the model.
- **Evidence cards**: the anomaly record, error templates, slow trace spans —
  each one verifiable.
- **Suggested action**: a concrete proposal (human applies it).
- **Postmortem**: a Google-SRE-style markdown report, ready to paste.

**5. Chat with it (20 s).**
Chat page → *"What happened to payment?"* → answered from the stored incident
with a link. Then try *"Why is order slow?"* → fresh analysis for order; the
engine still blames the payment path.

**6. Clean up (5 s).**
**Stop all** in the top bar. Metrics recover within a minute.

## Variations worth showing

| Scenario | What it demonstrates |
|---|---|
| `payment_bad_deploy` | Change correlation: the deploy event is the smoking gun; the action proposes a rollback. |
| `payment_leak` | The memory detector (EWMA + z-score) catches a slow burn — this one takes several minutes. |
| `payment_cpu` | CPU starvation vs network latency: same symptom (latency), different cause — the category differs. |
| `inventory_errors` | Cascade from a non-obvious path: order fails, inventory is the root. |

## CLI version (for terminal people)

```bash
make rca s=payment     # prints the incident + postmortem to stdout
```

## Numbers to quote

After a `make benchmark` run, open `benchmark/runs/<ts>/report.md` and show
the accuracy table — "here is the number, here is how it was measured" is the
strongest sentence in this demo.
