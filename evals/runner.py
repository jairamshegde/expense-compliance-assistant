"""Runs DeepEval metrics over a suite's cases and applies the suite's gates to each split.

DeepEval's own test command fails when any one case fails. The targets are rates, so the gates are
applied here.
"""

import json
import statistics
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from deepeval import evaluate
from deepeval.evaluate.configs import AsyncConfig, CacheConfig, DisplayConfig
from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase

from evals.run import SPLITS, Case
from evals.usage import Prices, cost_usd

Row = dict[str, Any]  # A case's facts, with its id, `passed` and `reasons`.


@dataclass(frozen=True)
class Gate:
    """A pass mark. `count` gives what passed and the total in one row."""

    name: str
    target: float | None  # None: shown, and never fails the run.
    count: Callable[[Row], tuple[int, int]]


def cases_passed(target: float) -> Gate:
    return Gate("Cases passed", target, lambda row: (int(row["passed"]), 1))


def play_all[T](
    cases: Sequence[T], play: Callable[[T], LLMTestCase], repeat: int = 1
) -> list[LLMTestCase]:
    """Play every case, then every case again. The progress goes to stderr."""
    played = []
    for run in range(1, repeat + 1):
        for number, case in enumerate(cases, start=1):
            print(f"run {run}/{repeat}, case {number}/{len(cases)}", file=sys.stderr)
            played.append(play(case))
    return played


def run_metrics(
    suite: str,
    cases: list[LLMTestCase],
    metrics: list[BaseMetric],
    gates: Sequence[Gate],
    out_dir: Path,
    meta: dict[str, Any],
    blocked: Sequence[Case] = (),
    prices: Prices | None = None,
) -> bool:
    """Print a line per case and a score per gate and split, write a JSON summary, and return
    whether every split that ran meets every gate. A case passes when all its metrics pass. A case
    that ran several times has one row per run, and each row counts."""
    results = evaluate(
        cases,
        metrics,
        async_config=AsyncConfig(run_async=False),
        display_config=DisplayConfig(
            print_results=False, show_indicator=False, inspect_after_run=False
        ),
        cache_config=CacheConfig(write_cache=False),
    ).test_results

    rows: list[Row] = []
    for result in results:
        reasons = [f"{m.name}: {m.reason}" for m in result.metrics_data or [] if not m.success]
        row = {
            **(result.metadata or {}),
            "id": result.name,
            "passed": not reasons,
            "reasons": reasons,
        }
        if prices and "llm_calls" in row:
            row["cost_usd"] = cost_usd(row, prices)
        rows.append(row)
        print(f"{'FAIL' if reasons else 'PASS'} {result.name}  {result.input!r}{_usage(row)}")
        for reason in reasons:
            print(f"     {reason}")
    for case in blocked:
        print(f"SKIP {case['id']}  waits for {case['blocked_by']}")

    runs: dict[str, list[bool]] = {}
    for row in rows:
        runs.setdefault(row["id"], []).append(row["passed"])
    unstable = {i: [sum(r), len(r)] for i, r in runs.items() if 0 < sum(r) < len(r)}
    for case_id, (passed, total) in unstable.items():
        print(f"UNSTABLE {case_id}: {passed} of {total} passed")

    print()
    splits: dict[str, Any] = {}
    met = True
    for split in SPLITS:
        in_split = [r for r in rows if r["split"] == split]
        if not in_split:
            continue
        splits[split] = {"gates": {}}
        for gate in gates:
            score = _score(gate, in_split)
            splits[split]["gates"][gate.name] = score
            print(f"{split:<8} {gate.name:<18} {_score_text(gate, score, in_split)}")
            if gate.target is not None and score["score"] is not None:
                met = met and score["score"] >= gate.target
        ids = {r["id"] for r in in_split}
        if len(in_split) > len(ids):
            every = sum(all(runs[i]) for i in ids)
            splits[split]["every_run"] = {"passed": every, "total": len(ids)}
            print(f"{split:<8} {'Passed every run':<18} {every}/{len(ids)} (not gated)")
    _print_usage(rows)

    stamp = datetime.now(UTC)
    summary = {
        "suite": suite,
        **meta,
        "run_at": stamp.isoformat(),
        "splits": splits,
        "unstable": unstable,
        "blocked": [c["id"] for c in blocked],
        "cases": rows,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{suite}-{stamp:%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(summary, indent=2))
    print(f"Summary: {path}")
    return met


def _score(gate: Gate, rows: list[Row]) -> dict[str, Any]:
    counts = [gate.count(r) for r in rows]
    passed, total = sum(p for p, _ in counts), sum(t for _, t in counts)
    score = passed / total if total else None
    return {"passed": passed, "total": total, "score": score, "target": gate.target}


def _score_text(gate: Gate, score: dict[str, Any], rows: list[Row]) -> str:
    if score["score"] is None:
        return "no cases"
    text = f"{score['passed']}/{score['total']} = {score['score']:.1%}"
    if gate.target is not None:
        return f"{text} (target {gate.target:.0%})"
    counts = [(r["id"], *gate.count(r)) for r in rows]
    missed = dict.fromkeys(i for i, passed, total in counts if passed < total)
    return f"{text} (not gated)" + (f"  missed {', '.join(missed)}" if missed else "")


def _usage(row: Row) -> str:
    if "llm_calls" not in row:
        return ""
    cost = f", ${row['cost_usd']:.5f}" if "cost_usd" in row else ""
    return f"  ({row['llm_calls']} calls, {row['latency_ms'] / 1000:.1f} s{cost})"


def _print_usage(rows: list[Row]) -> None:
    counted = [r for r in rows if "llm_calls" in r]
    if not counted:
        return
    total = {
        k: sum(r[k] for r in counted)
        for k in ("llm_calls", "input_tokens", "cached_tokens", "output_tokens")
    }
    times = sorted(r["latency_ms"] for r in counted)
    p95 = times[round(0.95 * (len(times) - 1))]
    print(
        f"\nUsage: {total['llm_calls']} LLM calls, {total['input_tokens']} input tokens"
        f" ({total['cached_tokens']} cached), {total['output_tokens']} output tokens;"
        f" p50 {statistics.median(times) / 1000:.1f} s, p95 {p95 / 1000:.1f} s per case"
    )
    if "cost_usd" in counted[0]:
        cost = sum(r["cost_usd"] for r in counted)
        print(f"Cost: ${cost:.4f}, ${cost / len(counted):.5f} per case")
