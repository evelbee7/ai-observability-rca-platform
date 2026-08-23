"""Scenario evaluation: incident vs ground truth.

Scoring is intentionally conservative and split into independent signals:

- ``detected``       — the automatic loop (detector -> engine) produced an
                       incident during the scenario window without any help;
- ``root_ok``        — ``incident.root_service`` matches the expectation;
- ``category_ok``    — ``incident.cause_category`` matches;
- ``propagation_ok`` — every expected service is named in the propagation
                       chain (None when the scenario expects no propagation).

``passed`` (the headline accuracy) = root_ok AND category_ok; ``full_chain``
additionally requires detection and propagation. Keeping them separate shows
*where* the pipeline fails instead of hiding it in one number.
"""

from __future__ import annotations

from rca_common.schemas import ScenarioDef, normalize_category


def evaluate_scenario(
    scenario: ScenarioDef, incident: dict | None, detected: bool
) -> dict:
    expected = scenario.expected
    result = {
        "name": scenario.name,
        "detected": detected,
        "root_ok": False,
        "category_ok": False,
        "propagation_ok": None,
        "incident_id": None,
        "notes": [],
    }
    if incident is None:
        result["notes"].append("no incident produced")
        result["passed"] = False
        result["full_chain"] = False
        return result

    result["incident_id"] = incident.get("id")
    root_service = (incident.get("root_service") or incident.get("service") or "").strip()
    result["root_ok"] = root_service == expected.root_service
    if not result["root_ok"]:
        result["notes"].append(f"root_service={root_service!r}, expected {expected.root_service!r}")

    category = normalize_category(str(incident.get("cause_category", "")))
    result["category_ok"] = category == normalize_category(expected.cause_category)
    if not result["category_ok"]:
        result["notes"].append(f"category={category!r}, expected {expected.cause_category!r}")

    if expected.propagation_contains:
        present = {step.get("service", "") for step in incident.get("propagation", [])}
        missing = [s for s in expected.propagation_contains if s not in present]
        result["propagation_ok"] = not missing
        if missing:
            result["notes"].append(f"propagation missing: {missing}")

    result["passed"] = result["root_ok"] and result["category_ok"]
    result["full_chain"] = (
        result["passed"]
        and detected
        and (result["propagation_ok"] is not False)
    )
    return result
