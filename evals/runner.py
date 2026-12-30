"""Runs DeepEval metrics over a suite's cases and gates each split on its pass rate.

DeepEval's own test command fails when any one case fails. The targets are rates, so the gate is
applied here.
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from deepeval import evaluate
from deepeval.evaluate.configs import AsyncConfig, CacheConfig, DisplayConfig
from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase

from evals.run import SPLITS, Case


def run_metrics(
    suite: str,
    cases: list[LLMTestCase],
    metrics: list[BaseMetric],
    target: float,
    out_dir: Path,
    meta: dict[str, Any],
    blocked: Sequence[Case] = (),
) -> bool:
    """Print a line per case and a score per split, write a JSON summary, and return whether
    every split that ran meets the target. A case passes when all its metrics pass."""
    results = evaluate(
        cases,
        metrics,
        async_config=AsyncConfig(run_async=False),
        display_config=DisplayConfig(
            print_results=False, show_indicator=False, inspect_after_run=False
        ),
        cache_config=CacheConfig(write_cache=False),
    ).test_results

    rows = []
    for result in results:
        reasons = [f"{m.name}: {m.reason}" for m in result.metrics_data or [] if not m.success]
        facts = result.metadata or {}
        rows.append({"id": result.name, "passed": not reasons, "reasons": reasons, **facts})
        print(f"{'FAIL' if reasons else 'PASS'} {result.name}  {result.input!r}")
        for reason in reasons:
            print(f"     {reason}")
    for case in blocked:
        print(f"SKIP {case['id']}  waits for {case['blocked_by']}")

    splits = {}
    print()
    for split in SPLITS:
        passed = [r["passed"] for r in rows if r["split"] == split]
        if passed:
            score = sum(passed) / len(passed)
            splits[split] = {"passed": sum(passed), "total": len(passed), "score": score}
            print(f"{split:<8} {sum(passed)}/{len(passed)} = {score:.1%} (target {target:.0%})")

    stamp = datetime.now(UTC)
    summary = {
        "suite": suite,
        **meta,
        "run_at": stamp.isoformat(),
        "target": target,
        "splits": splits,
        "blocked": [c["id"] for c in blocked],
        "cases": rows,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{suite}-{stamp:%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(summary, indent=2))
    print(f"Summary: {path}")
    return all(s["score"] >= target for s in splits.values())
