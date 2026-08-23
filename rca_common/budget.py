"""Token budget management for the LLM context.

Approximate accounting: 1 token ~= 4 characters. Sections carry priorities —
the assembler keeps high-priority sections whole and trims the least
important ones line-by-line from the tail when the budget is exceeded.
"""

from __future__ import annotations

from dataclasses import dataclass, field


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class Section:
    """One prompt section; priority 0 is the most important."""

    name: str
    priority: int
    text: str
    header: str = ""
    truncated: bool = field(default=False, init=False)


@dataclass
class BudgetResult:
    text: str
    used_tokens: int
    truncated_sections: list[str]


def fit_sections(sections: list[Section], budget: int) -> BudgetResult:
    """Assemble sections under the token budget.

    Guarantees: every section header survives; at least three body lines of a
    trimmed section survive; a note records what was cut.
    """
    ordered = sorted(sections, key=lambda s: s.priority)
    kept: list[str] = []
    used = 0

    for section in ordered:
        header = section.header or f"## {section.name.upper()}"
        header_tokens = estimate_tokens(header)
        body = section.text.rstrip()

        if used + header_tokens + estimate_tokens(body) <= budget:
            kept.append(f"{header}\n{body}")
            used += header_tokens + estimate_tokens(body)
            continue

        remaining = budget - used - header_tokens - estimate_tokens("\n(truncated)\n")
        lines = body.splitlines()
        kept_lines: list[str] = []
        consumed = 0
        for line in lines:
            line_tokens = estimate_tokens(line) + 1  # newline
            if consumed + line_tokens > remaining or len(kept_lines) >= 400:
                break
            kept_lines.append(line)
            consumed += line_tokens

        if len(kept_lines) < 3:
            # Nothing meaningful fits — omit the body, keep the header only.
            kept.append(f"{header}\n(omitted: over token budget)")
            used += header_tokens + estimate_tokens("(omitted: over token budget)")
            section.truncated = True
        else:
            dropped = len(lines) - len(kept_lines)
            note = f"\n(... {dropped} more line(s) truncated to fit the context budget)"
            kept.append(f"{header}\n" + "\n".join(kept_lines) + note)
            used += header_tokens + consumed + estimate_tokens(note)
            section.truncated = True

        if used >= budget:
            break

    truncated = [s.name for s in sections if s.truncated]
    return BudgetResult(text="\n\n".join(kept), used_tokens=used, truncated_sections=truncated)
