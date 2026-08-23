from runner.evaluate import evaluate_scenario

from rca_common.schemas import ScenarioDef


def _scenario(root="payment", category="bug_logic", propagation=("order",)) -> ScenarioDef:
    return ScenarioDef(
        name="x",
        title="t",
        injection={"type": "errors", "target": root},
        expected={
            "root_service": root,
            "cause_category": category,
            "propagation_contains": list(propagation),
        },
    )


def _incident(root="payment", category="bug_logic", propagation=(("order", "timeouts"),)):
    return {
        "id": "abc",
        "service": "order",
        "root_service": root,
        "cause_category": category,
        "propagation": [{"service": s, "effect": e} for s, e in propagation],
    }


def test_full_pass():
    result = evaluate_scenario(_scenario(), _incident(), detected=True)
    assert result["passed"] and result["full_chain"]
    assert result["root_ok"] and result["category_ok"] and result["propagation_ok"]


def test_wrong_root_fails():
    result = evaluate_scenario(_scenario(), _incident(root="order"), detected=True)
    assert not result["root_ok"]
    assert not result["passed"]


def test_category_is_normalized():
    result = evaluate_scenario(_scenario(), _incident(category="Bug Logic"), detected=True)
    assert result["category_ok"]


def test_missing_propagation_fails_but_root_counts():
    result = evaluate_scenario(_scenario(), _incident(propagation=()), detected=True)
    assert result["passed"]
    assert not result["full_chain"]
    assert result["propagation_ok"] is False


def test_no_incident_is_total_failure():
    result = evaluate_scenario(_scenario(), None, detected=False)
    assert not result["passed"]
    assert "no incident" in result["notes"][0]


def test_manual_trigger_still_scores_quality():
    result = evaluate_scenario(_scenario(), _incident(), detected=False)
    assert result["passed"]
    assert not result["full_chain"]  # detection leg failed
