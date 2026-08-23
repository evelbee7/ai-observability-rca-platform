"""Benchmark report rendering (markdown + machine-readable summary)."""

from __future__ import annotations

from datetime import UTC, datetime


def _mark(flag: bool | None) -> str:
    if flag is None:
        return "—"
    return "PASS" if flag else "FAIL"


def render_report(results: list[dict], meta: dict) -> tuple[str, dict]:
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    full_chain = sum(1 for r in results if r.get("full_chain"))
    detected = sum(1 for r in results if r["detected"])
    accuracy_line = (
        f"- **RCA accuracy (root + category correct): {passed}/{total} "
        f"= {passed / total:.0%}**"
        if total
        else "- no scenarios ran"
    )

    lines = [
        "# RCA Benchmark Report",
        "",
        f"- **Run:** {meta.get('started_at')}",
        f"- **Prompt version:** {meta.get('prompt_version', 'n/a')}",
        f"- **Model:** {meta.get('model', 'n/a')}",
        f"- **Mode:** {'quick' if meta.get('quick') else 'full'}",
        "",
        "## Summary",
        "",
        accuracy_line,
        f"- Full chain (auto-detected + correct + propagation): {full_chain}/{total}",
        f"- Auto-detected (detector -> engine, no help): {detected}/{total}",
        "",
        "## Per-scenario results",
        "",
        "| scenario | detected | root | category | propagation | passed | notes |",
        "|----------|----------|------|----------|-------------|--------|-------|",
    ]
    for r in results:
        notes = "; ".join(r["notes"]) if r["notes"] else ""
        lines.append(
            f"| {r['name']} | {_mark(r['detected'])} | {_mark(r['root_ok'])} | "
            f"{_mark(r['category_ok'])} | {_mark(r['propagation_ok'])} | "
            f"**{_mark(r['passed'])}** | {notes} |"
        )
    lines += [
        "",
        "## Methodology",
        "",
        "- Each scenario injects a fault with a known ground-truth root cause,",
        "  waits for the *automatic* pipeline (anomaly detector -> RCA engine)",
        "  to react, and scores the produced incident.",
        "- If nothing was auto-detected within the window, the runner triggers",
        "  the engine directly (`trigger=benchmark`) so RCA quality is always",
        "  measured; such rows count as `detected = FAIL`.",
        "- The runner never tells the engine what was injected.",
        "",
    ]
    summary = {
        "started_at": meta.get("started_at"),
        "prompt_version": meta.get("prompt_version"),
        "model": meta.get("model"),
        "quick": bool(meta.get("quick")),
        "total": total,
        "passed": passed,
        "full_chain": full_chain,
        "auto_detected": detected,
        "accuracy": round(passed / total, 3) if total else None,
        "results": results,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    return "\n".join(lines), summary
