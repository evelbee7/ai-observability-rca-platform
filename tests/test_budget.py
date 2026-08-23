from rca_common.budget import Section, estimate_tokens, fit_sections


def test_estimate_tokens():
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("x" * 400) == 100


def _section(name: str, priority: int, lines: int, line_len: int = 40) -> Section:
    body = "\n".join(f"line {i} {'y' * line_len}" for i in range(lines))
    return Section(name=name, priority=priority, text=body)


def test_all_sections_fit_when_budget_generous():
    sections = [_section("a", 0, 5), _section("b", 1, 5)]
    result = fit_sections(sections, budget=10_000)
    assert result.used_tokens <= 10_000
    assert "line 4" in result.text
    assert result.truncated_sections == []


def test_low_priority_section_gets_trimmed_first():
    important = _section("important", 0, 5)
    filler = _section("filler", 5, 200)
    budget = estimate_tokens(important.text) + estimate_tokens(important.header) + 200
    result = fit_sections([important, filler], budget=budget)
    assert "line 4" in result.text  # important survived whole
    assert "filler" in result.truncated_sections
    assert "truncated" in result.text


def test_header_survives_even_when_body_omitted():
    tiny = fit_sections([_section("s", 0, 100)], budget=30)
    assert "## S" in tiny.text
    assert "omitted" in tiny.text
    assert tiny.truncated_sections == ["s"]
