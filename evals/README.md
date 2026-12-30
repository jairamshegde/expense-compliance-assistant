# Evals

Each suite runs with `python -m evals.run <suite>`.

| Suite | What it checks | LLM calls |
| --- | --- | --- |
| `routing` | The supervisor picks the right agents | Yes |
| `retrieval` | Policy search configurations, by Recall@5 and MRR | Yes |
| `rag` | Policy answers: citations, and "not covered" when the policy has no answer | Yes |
| `judge` | The answer judge against hand labels | Yes |
| `policy_checks` | The policy rules on the 371 seed expenses | No |
| `policy_checks --fields` | Also the policy fields the agent fills from plain words | Yes |
| `e2e` | Whole conversations: agents, tools, saved expenses, approvals and citations | Yes |

## Pass marks

A suite exits with an error when a split misses one of its marks.

| Suite | What is counted | Pass mark |
| --- | --- | --- |
| `routing`, `e2e` | Cases passed | 95% |
| `rag` | Answerable questions that are answered and cite an expected section | 90% |
| `rag` | Questions the policy doesn't answer that get the "not covered" reply | 100% |
| `policy_checks --fields` | Saved details that are right | 95% |
| `policy_checks` | Real warnings found, and warnings that are real | 98% and 90% |

The judge's score, replies that name the section, and extra saved expenses are printed as "not gated".

`rag` runs the strategy the app uses, the whole policy in the prompt. `--strategies
stuffing,retrieval` compares it with retrieval, and then both have to meet the marks.

## Repeats, cost and time

These options work with `routing`, `rag`, `policy_checks --fields` and `e2e`.

- `--repeat 3` runs every case three times, because answers vary. Every run counts in the score. A case
  with mixed results is listed as `UNSTABLE`, and the share of cases that passed every run is printed.
- `--prices input,cached,output`, in dollars per million tokens, adds the cost per case and in total.
  The judge's tokens are printed apart and are not in that cost.

## Splits

Every case is in the `dev` or the `holdout` split. Prompts may be tuned on dev cases. Holdout cases
are only scored: when a holdout failure is used to fix something, the case moves to `dev` and a new
one replaces it. `policy_checks.json` has no split, because it tests rules in code.

The four suites that run the agents score each split apart. `--split dev` runs one split and
`--cases e2e-01,e2e-02` runs some cases. `retrieval` and `judge` use only dev cases.

## End-to-end cases

- `followups` answer the agent's questions. They are sent only while nothing is saved.
- One message or decision may use at most 6 LLM calls. More means the agent is repeating itself, and the
  case fails.
- Tools are checked by name. Their arguments are checked through the saved expense.
- `blocked_by` names the milestone a case waits for. Blocked cases are listed and not counted.
- `must_not`, `note` and an `answer` other than "not covered by the policy" are not graded. The `rag`
  suite judges whether an answer is correct.

[DeepEval](https://github.com/confident-ai/deepeval) runs the checks of the four suites
([ADR-0009](../docs/adr/0009-evaluation-tools.md)).

## Results

The scores vary between runs. Each run writes its results to `evals/.out/`. The [ADRs](../docs/adr)
record the decisions the results support. The cases live in [datasets/](datasets).
