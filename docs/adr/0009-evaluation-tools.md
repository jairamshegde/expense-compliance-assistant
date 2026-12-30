# ADR-0009: Evaluation tools

Status: Accepted · Date: 2026-12-30

## Context

The eval suites were scripts with one score each, and every case was visible while the prompts were
written, so the scores were optimistic. The project needs held-out scores, checks on whole
conversations, a gate for pull requests, and later a view of quality on live answers. Traces
already go to Arize (ADR-0008).

## Options

| Option | For | Against |
|---|---|---|
| **DeepEval before merge, Arize AX after deploy** | Test cases, agent metrics and custom metrics; AX already has the live traces | A large dev dependency |
| Arize for both | No new vendor | The agent checks and the pass/fail step would be our own code |
| RAGAS and the current scripts | Known for RAG metrics | Most checks here are about agent behaviour, and the RAG suite exists |

## Decision

**DeepEval runs the evals before a merge. Arize AX will score live answers (M5.5).**

**Code grades whatever has an exact answer:** agents, tools, saved fields, approvals, citations and
"not covered". A model judges only whether an answer is correct, with the judge in `evals/judge.py`,
which is checked against hand labels.

**The gate is ours.** DeepEval's test command fails when any one case fails, but the targets are
rates. `evals/runner.py` calls DeepEval's `evaluate()`, then compares the pass rate of each split
with the target.

**Two splits.** Prompts may be tuned on `dev` cases. `holdout` cases are only scored. When a holdout
failure is used to fix something, the case moves to `dev` and a new one replaces it.

**DeepEval stays out of everything else.** It is a dev dependency, so the production image doesn't
have it. Its usage data and its own loading of `.env` are off. Its pytest plugin is off too: it
loads `.env` into every test run, and the tests must work without keys.

## Consequences

- The first holdout run found two router mistakes that the dev cases, at 100%, did not show. The
  router's rules were fixed and the two cases replaced. The replacements test the same weaknesses,
  so passing them is weaker evidence than passing cases written before the fix.
- Holdout sets are small. One failure in 15 routing cases is already below 95%, so read the counts
  next to the rate.
- The holdout cases were drafted by a model that had seen the dev cases, and a person reviewed every
  label. They are held out from tuning, not collected from real users.
- DeepEval adds many packages to the dev install and CI.
