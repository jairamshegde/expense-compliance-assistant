# ADR-0001: Supervisor as a router over subgraphs, not subagents as tools

Status: Accepted · Date: 2026-11-22

## Context

The supervisor sends each request to specialist agents. Two designs were built
on the same expense agent, the same routing rules and the same 38 labelled cases
(25 single-turn, 13 multi-turn):

- **Router + subgraphs:** one structured LLM call plans which agents to visit;
  code carries out the plan; each specialist replies to the user directly.
- **Subagents as tools:** a supervisor LLM calls each specialist as a tool,
  reads the result, decides again, and writes the reply itself.

## Evidence

Measured with `python -m experiments.subagents_as_tools.eval` on 2026-12-08
(OpenAI `gpt-6-luna`, one run of each design):

| | Router + subgraphs | Subagents as tools |
| --- | --- | --- |
| LLM calls for a simple add | 3 | 4 |
| Routing eval | 37/38 | 34/38 first call, 37/38 full path |
| Follow-ups (13 multi-turn cases) | 12/13 | 11/13 first call, 12/13 full path |
| Specialist's wording on a simple add | Reaches the user unchanged | Passed on unchanged in this run |
| Next step depends on a result | Cannot: plans before any result | Handles it |
| Guaranteed steps | Fixed edges | Only code inside a tool |

- The full path feeds fake specialist results and stops after 4 supervisor calls.
- Both designs missed `mt-06` ("nah" after the expense agent's offer). The router
  passed it in two other runs on the same day, so this is run-to-run variance.
- The first call alone misses the second request in two-part messages (`route-15`,
  `route-17`, `mt-09`). The full path finds it, so a first-call eval understates
  this design.
- In earlier hand runs, the tools supervisor reworded the specialist's reply and
  once dropped an assumed city. One add is not enough to measure how often.
- All scores come from the cases the routing rules were tuned on. A held-out set
  is needed before treating them as baselines.

## Decision

Use the router with specialists as subgraphs for the main flow, because:

- everyday requests can be planned before any result is seen;
- the policy check after every add must always run;
- users need exact policy citations and the agent's assumptions;
- the 5-second response target leaves no room for an extra LLM call per turn.

## Consequences

- One fewer LLM call per turn, and specialists can stream to the user.
- Follow-up handling is code: conversation context plus `last_agent`.
- Requests whose next step depends on a result (for example, resolving a
  flagged claim) need a full supervisor. That will be added as one subgraph
  inside the main graph, not by replacing it.
- Evaluating a full supervisor requires a path eval with fake tool results and
  a step limit; a first-call eval understates it.
- Steps that must always happen go in code, never in an LLM's choice.
