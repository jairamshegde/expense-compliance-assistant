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

The `rag` and `policy_checks --fields` suites accept `--prices input,cached,output` in dollars per million tokens and print the
cost of the run.

The scores vary between runs. Each run writes its results to `evals/.out/`. The [ADRs](../docs/adr)
record the decisions the results support. The cases live in [datasets/](datasets).
