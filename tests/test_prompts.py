import sys
from pathlib import Path

# prompts.py lives in the rca_engine service package; it is pure (imports only
# rca_common), so we import it directly by path.
ENGINE_DIR = Path(__file__).resolve().parent.parent / "services" / "rca_engine"
sys.path.insert(0, str(ENGINE_DIR))

from app.prompts import PROMPT_VERSION, render_system, render_user  # noqa: E402

from rca_common.schemas import CAUSE_CATEGORIES  # noqa: E402


def test_prompt_version_is_pinned():
    assert PROMPT_VERSION.startswith("v")


def test_system_prompt_lists_all_categories():
    system = render_system()
    for category in CAUSE_CATEGORIES:
        assert category in system


def test_system_prompt_has_anti_hallucination_rules():
    system = render_system()
    assert "never invent" in system.lower()
    assert "evidence_ids" in system
    assert "root_service" in system


def test_user_prompt_wraps_context():
    user = render_user("SOME DATA")
    assert "SOME DATA" in user
    assert "JSON" in user
