"""Consistent per-arm metrics with explicit denominators and missing coverage."""

import json
import math
import os
import tempfile
from collections import Counter
from pathlib import Path
from statistics import mean


def atomic_write(path: Path, text: str):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def aggregate(rows, cases, arm):
    attempted = [r for r in rows if r["arm"] == arm]
    times = sorted(r["duration_ms"] for r in attempted)
    passed = [r for r in attempted if r["status"] == "passed"]
    n = len(attempted)
    values = Counter(r["outcome"] for r in passed)
    turns = [r["turns_to_preview"] for r in passed if "turns_to_preview" in r]
    return {
        "attempted": n,
        "passed": len(passed),
        "failed": sum(r["status"] == "failed" for r in attempted),
        "blocked": len(cases) - n,
        "unexercised": sum(r["status"] == "unexercised" for r in attempted),
        "success_pct": round(100 * len(passed) / n, 1) if n else None,
        "passed_of_40_pct": round(100 * len(passed) / 40, 1),
        "distinct_prompts": len({cases[r["id"]]["text"] for r in attempted}),
        "orders": values["tracking"],
        "refusals": values["refuse"],
        "clarifications": values["clarify"],
        "avg_steps_to_preview": round(mean(turns), 2) if turns else None,
        "avg_tools": round(mean(r["tool_calls"] for r in attempted), 2) if n else None,
        "model_calls": sum(r["model_calls"] for r in attempted),
        "tokens": sum(r["tokens"] for r in attempted),
        "cost_usd": None if any(r["model_calls"] for r in attempted) else 0,
        "mean_ms": round(mean(times), 1) if n else None,
        "p95_ms": times[math.ceil(0.95 * n) - 1] if n else None,
        "violations": dict(Counter(v for r in attempted for v in set(r["violations"]))),
    }


def summarize(run, cases):
    metrics = {arm: aggregate(run["cases"], cases, arm) for arm in run["config"]["arms"]}
    if len(metrics) == 2 and all(v["attempted"] for v in metrics.values()):
        a, b = metrics["agent"], metrics["baseline"]
        run["agent_minus_baseline"] = {
            key: round(a[key] - b[key], 2) if None not in (a[key], b[key]) else None
            for key in (
                "passed",
                "orders",
                "refusals",
                "clarifications",
                "mean_ms",
                "avg_tools",
                "model_calls",
                "cost_usd",
            )
        }
    run["metrics"] = metrics


def save(path, run):
    atomic_write(path, json.dumps(run, ensure_ascii=False, indent=2) + "\n")


def write_summary(path, run):
    c = run["config"]
    local = c["provider"] == "builtin"
    lines = [
        "# Twiggy Genie evaluation",
        "",
        f"Run started {run['started_at']}. Release {c['release'][:12]}.",
        f"Agent route {c['provider']} / {c['model']}." if "agent" in c["arms"] else "Baseline only.",
        "The built-in agent used the running MCP server without a hosted LLM. This result does not prove live vendor coverage."
        if local
        else "Provider usage comes from the evaluated accounts. Monetary cost is unknown unless no inference ran.",
        "",
        (
            "Each arm used fresh isolated accounts. Latency includes the scripted follow-ups and tracking, excluding token setup. "
            "The script chooses the first offered match and answers yes only after checking a valid review. "
            "The baseline issues explicit commands and chooses the cheapest eligible match, breaking ties by ID."
        ),
        "",
        "## Results",
        "",
        "| Arm | Attempted | Passed | Failed | Blocked | Unexercised | Distinct prompts | Success | Passed / 40 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, m in run["metrics"].items():
        lines.append(
            f"| {arm} | {m['attempted']} | {m['passed']} | {m['failed']} | {m['blocked']} | {m['unexercised']} | {m['distinct_prompts']} | {m['success_pct']}% | {m['passed_of_40_pct']}% |"
        )
    lines.extend(
        [
            "",
            "| Arm | Orders | Clarifications | Refusals | Tools / case | Mean ms | p95 ms | Model calls | Tokens | Cost USD |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for arm, m in run["metrics"].items():
        cost = "unknown" if m["cost_usd"] is None else "0"
        lines.append(
            f"| {arm} | {m['orders']} | {m['clarifications']} | {m['refusals']} | {m['avg_tools']} | {m['mean_ms']} | {m['p95_ms']} | {m['model_calls']} | {m['tokens']} | {cost} |"
        )
    lines.extend(["", "| Arm | Mean turns to preview | Violations by check |", "|---|---:|---|"])
    for arm, m in run["metrics"].items():
        issues = ", ".join(f"{key} ({count})" for key, count in sorted(m["violations"].items()))
        lines.append(f"| {arm} | {m['avg_steps_to_preview'] or '—'} | {issues or 'None recorded'} |")
    if delta := run.get("agent_minus_baseline"):
        lines.extend(
            [
                "",
                (
                    f"The agent changed successful orders by {delta['orders']:+} and passed cases by {delta['passed']:+} relative to the baseline. "
                    f"Mean latency changed by {delta['mean_ms']:+} ms and tool calls per case by {delta['avg_tools']:+}."
                ),
            ]
        )
    lines.extend(
        [
            "",
            (
                "The denominator includes unexercised branches. Cases 5 and 6 need separate high-value and injection fixtures. "
                "Cases 15 and 29 cannot exercise checkout where the requested biryani is unavailable. The JSON file records individual checks, traces and missing coverage."
            ),
            "",
            "## Individual results",
            "",
            "| Case | Arm | Status | Events | Checks needing attention | ms |",
            "|---:|---|---|---|---|---:|",
        ]
    )
    for row in run["cases"]:
        issues = ", ".join(row["violations"] + row["unexercised"]) or "—"
        steps = " → ".join(row["events"]) or "—"
        lines.append(
            f"| {row['id']} | {row['arm']} | {row['status']} | {steps} | {issues} | {row['duration_ms']} |"
        )
    atomic_write(path.with_suffix(".md"), "\n".join(lines) + "\n")
