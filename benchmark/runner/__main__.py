"""Fault-injection benchmark entry point.

Run against a live stack (docker compose or k3s)::

    # from the repo root, inside the stack network (see Makefile target)
    python -m runner                             # full run
    python -m runner --quick                     # 2-minute injections (CI-ish)
    python -m runner --only payment_netlat       # single scenario
    python -m runner --api-url http://localhost:8030 --engine-url http://localhost:8020

Per scenario:
1. stop any active chaos and let the system settle;
2. start the injection and wait for the *automatic* pipeline (anomaly
   detector -> RCA engine) to create an incident;
3. if nothing was detected within the window, trigger the engine directly
   (``trigger=benchmark``) so RCA quality is still measured;
4. score the incident against ground truth (see evaluate.py) and stop chaos.

Outputs: ``benchmark/runs/<timestamp>/report.md`` + ``summary.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import yaml

from rca_common.schemas import ScenarioDef, load_scenario
from runner import evaluate, report

logger = logging.getLogger("benchmark")

SETTLE_S_FULL = 90
SETTLE_S_QUICK = 30
DETECTION_BUFFER_S = 300
POLL_INTERVAL_S = 10
QUICK_DURATION_MIN = 2


def load_scenarios(scenarios_dir: Path, only: str | None) -> list[ScenarioDef]:
    scenarios = []
    for file in sorted(scenarios_dir.glob("*.yaml")):
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        scenario = load_scenario(data)
        if only and scenario.name != only:
            continue
        scenarios.append(scenario)
    return scenarios


def _chaos(client: httpx.Client, method: str, path: str, json_body: dict | None = None) -> dict:
    response = client.request(method, path, json=json_body)
    response.raise_for_status()
    return response.json() if response.content else {}


def _incidents_since(client: httpx.Client, api_url: str, since_iso: str) -> list[dict]:
    response = client.get(f"{api_url}/api/incidents", params={"limit": 50})
    response.raise_for_status()
    incidents = response.json()
    return [i for i in incidents if str(i.get("detected_at", "")) >= since_iso]


def run_scenario(
    scenario: ScenarioDef, client: httpx.Client, args, settings
) -> dict:
    from rca_common.graph import neighborhood

    print(f"\n=== scenario: {scenario.name} ({scenario.injection.type} on "
          f"{scenario.injection.target}) ===")
    _chaos(client, "POST", f"{args.chaos_url}/stop")

    settle = SETTLE_S_QUICK if args.quick else SETTLE_S_FULL
    print(f"settling {settle}s ...")
    time.sleep(settle)

    duration_min = QUICK_DURATION_MIN if args.quick else None
    body = {"duration_min": duration_min} if duration_min else {}
    _chaos(client, "POST", f"{args.chaos_url}/scenarios/{scenario.name}/start", body)
    started_at = datetime.now(UTC).isoformat()
    window_s = (duration_min or scenario.injection.duration_min) * 60 + DETECTION_BUFFER_S

    watched = set(neighborhood(scenario.injection.target))
    deadline = time.monotonic() + window_s
    incident: dict | None = None
    detected = False
    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_S)
        candidates = [
            i for i in _incidents_since(client, args.api_url, started_at)
            if i.get("service") in watched or i.get("root_service") in watched
        ]
        if candidates:
            incident = candidates[0]
            detected = True
            print(f"auto-detected incident {incident['id']} for {incident['service']}")
            break

    if incident is None:
        print("no auto-detection; triggering engine directly (trigger=benchmark)")
        try:
            response = client.post(
                f"{args.engine_url}/analyze",
                json={
                    "service": scenario.injection.target,
                    "trigger": "benchmark",
                    "window_minutes": 15,
                },
                timeout=300.0,
            )
            if response.status_code == 200:
                incident = response.json()["incident"]
            else:
                print(f"engine responded {response.status_code}: {response.text[:200]}")
        except httpx.HTTPError as exc:
            print(f"engine unreachable: {exc!r}")

    result = evaluate.evaluate_scenario(scenario, incident, detected)
    _chaos(client, "POST", f"{args.chaos_url}/stop")
    time.sleep(15)  # let failure rates recover before the next scenario
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="RCA fault-injection benchmark")
    parser.add_argument("--scenarios-dir", default="scenarios")
    parser.add_argument("--api-url", default="http://localhost:8030")
    parser.add_argument("--engine-url", default=None, help="default: RCA_ENGINE_URL env")
    parser.add_argument("--chaos-url", default=None, help="default: CHAOS_URL env")
    parser.add_argument("--only", default=None, help="run a single scenario by name")
    parser.add_argument("--quick", action="store_true", help="2-minute injections")
    parser.add_argument("--out", default=None, help="output dir (default benchmark/runs/<ts>)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    from rca_common.config import get_settings

    settings = get_settings()
    args.engine_url = args.engine_url or settings.rca_engine_url
    args.chaos_url = args.chaos_url or settings.chaos_url
    args.api_url = args.api_url or os.environ.get("API_URL", "http://localhost:8030")

    scenarios = load_scenarios(Path(args.scenarios_dir), args.only)
    if not scenarios:
        raise SystemExit(f"no scenarios found in {args.scenarios_dir}")

    started_at = datetime.now(UTC).isoformat()
    results = []
    with httpx.Client(timeout=httpx.Timeout(320.0)) as client:
        for scenario in scenarios:
            results.append(run_scenario(scenario, client, args, settings))

    # Prompt version / model come from the incidents actually produced — the
    # benchmark never trusts its own assumptions about what ran.
    prompt_version, model = "n/a", settings.llm_model
    with httpx.Client(timeout=30.0) as client:
        for result in results:
            if not result.get("incident_id"):
                continue
            try:
                detail = client.get(f"{args.api_url}/api/incidents/{result['incident_id']}")
                if detail.status_code == 200:
                    incident = detail.json()
                    prompt_version = incident.get("prompt_version", "n/a")
                    model = incident.get("model", settings.llm_model)
            except httpx.HTTPError:
                pass
            break

    meta = {
        "started_at": started_at,
        "prompt_version": prompt_version,
        "model": model,
        "quick": args.quick,
    }
    report_md, summary = report.render_report(results, meta)

    out_dir = Path(args.out) if args.out else Path("runs") / started_at.replace(":", "-")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.md").write_text(report_md, encoding="utf-8")
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    accuracy = summary.get("accuracy")
    print(f"\nRCA accuracy: {summary['passed']}/{summary['total']}"
          + (f" = {accuracy:.0%}" if accuracy is not None else ""))
    print(f"report: {out_dir / 'report.md'}")


if __name__ == "__main__":
    main()
