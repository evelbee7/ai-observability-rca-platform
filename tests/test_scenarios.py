from pathlib import Path

import yaml

from rca_common.graph import KNOWN_SERVICES
from rca_common.schemas import CAUSE_CATEGORIES, ScenarioDef, load_scenario

SCENARIO_DIR = Path(__file__).resolve().parent.parent / "benchmark" / "scenarios"


def _load_all() -> list[ScenarioDef]:
    scenarios = []
    for file in sorted(SCENARIO_DIR.glob("*.yaml")):
        scenarios.append(load_scenario(yaml.safe_load(file.read_text(encoding="utf-8"))))
    return scenarios


def test_all_scenarios_load_and_validate():
    scenarios = _load_all()
    assert len(scenarios) >= 5
    names = [s.name for s in scenarios]
    assert len(names) == len(set(names)), "scenario names must be unique"


def test_scenario_targets_and_categories_are_known():
    for scenario in _load_all():
        assert scenario.injection.target in KNOWN_SERVICES, scenario.name
        assert scenario.expected.root_service in KNOWN_SERVICES, scenario.name
        assert scenario.expected.cause_category in CAUSE_CATEGORIES, scenario.name
        assert scenario.injection.duration_min >= 2, scenario.name


def test_injection_types_are_diverse():
    types = {s.injection.type for s in _load_all()}
    assert {"errors", "netlat", "cpu", "leak", "bad_deploy"} <= types


def test_netlat_scenarios_declare_a_proxy():
    for scenario in _load_all():
        if scenario.injection.type == "netlat":
            assert scenario.injection.proxy, scenario.name
