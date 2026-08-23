"""Standalone RCA demo — one command from question to root cause.

The "vertical slice" of the platform: sends an analysis request to the RCA
engine and prints the resulting incident plus the generated postmortem.

Usage (against a running stack)::

    python scripts/rca_cli.py --service payment
    python scripts/rca_cli.py --service order --minutes 30
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Trigger one RCA analysis")
    parser.add_argument("--service", required=True, help="target service to analyse")
    parser.add_argument("--minutes", type=int, default=15, help="analysis window (minutes)")
    parser.add_argument(
        "--engine-url", default=None, help="default: RCA_ENGINE_URL env or http://localhost:8020"
    )
    args = parser.parse_args()

    from rca_common.config import get_settings

    engine_url = args.engine_url or get_settings().rca_engine_url

    try:
        response = httpx.post(
            f"{engine_url}/analyze",
            json={
                "service": args.service,
                "trigger": "manual",
                "window_minutes": args.minutes,
            },
            timeout=600.0,
        )
    except httpx.HTTPError as exc:
        print(f"rca-engine unreachable at {engine_url}: {exc!r}", file=sys.stderr)
        return 2

    if response.status_code == 422:
        print(f"no signal: {response.json().get('detail')}", file=sys.stderr)
        return 1
    if response.status_code != 200:
        print(f"engine error {response.status_code}: {response.text[:400]}", file=sys.stderr)
        return 2

    incident = response.json()["incident"]
    print("=" * 78)
    print(f"INCIDENT {incident['id']} — service={incident['service']} "
          f"root_service={incident.get('root_service')}")
    print(f"category: {incident['cause_category']}   confidence: {incident['confidence']:.0%} "
          f" latency: {incident['latency_ms']}ms")
    print("=" * 78)
    print(incident["root_cause"])
    print()
    for step in incident.get("propagation", []):
        print(f"  -> {step['service']}: {step['effect']}")
    print()
    if incident.get("suggested_action"):
        print(f"Suggested action: {incident['suggested_action']}")
    print()
    print("--- postmortem " + "-" * 62)
    print(incident.get("postmortem", ""))
    print()
    print("--- full incident JSON " + "-" * 55)
    print(json.dumps(incident, indent=2, ensure_ascii=False)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
