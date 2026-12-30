# Evals

Each suite runs with `python -m evals.run <suite>`.

| Suite | What it checks | LLM calls |
| --- | --- | --- |
| `routing` | The supervisor picks the right agents | Yes |
| `retrieval` | Policy search configurations, by Recall@5 and MRR | Yes |
| `rag` | Policy answers: the whole policy in context against retrieval | Yes |
| `judge` | The answer judge against hand labels | Yes |
| `policy_checks` | The policy rules on the 371 seed expenses | No |
| `policy_checks --fields` | Also the policy fields the agent fills from plain words | Yes |
| `e2e` | Whole conversations: agents, tools, saved expenses, approvals and citations | Yes |

The `rag` and `policy_checks --fields` suites accept `--prices input,cached,output` in dollars per million tokens and print the
cost of the run.

## Splits

Every case is in the `dev` or the `holdout` split. Prompts may be tuned on dev cases. Holdout cases
are only scored: when a holdout failure is used to fix something, the case moves to `dev` and a new
one replaces it. `policy_checks.json` has no split, because it tests rules in code.

`routing` and `e2e` score each split apart, and each must reach 95%. `--split dev` runs one split and
`--cases e2e-01,e2e-02` runs some cases. The other suites use only dev cases for now.

## End-to-end cases

- `followups` answer the agent's questions. They are sent only while nothing is saved.
- `blocked_by` names the milestone a case waits for. Blocked cases are listed and not counted.
- `must_not`, `note` and an `answer` other than "not covered by the policy" are not graded. The `rag`
  suite judges whether an answer is correct.

[DeepEval](https://github.com/confident-ai/deepeval) runs the metrics of these two suites
([ADR-0009](../docs/adr/0009-evaluation-tools.md)).

## Results

The scores vary between runs. Each run writes its results to `evals/.out/`. The [ADRs](../docs/adr)
record the decisions the results support. The cases live in [datasets/](datasets).
