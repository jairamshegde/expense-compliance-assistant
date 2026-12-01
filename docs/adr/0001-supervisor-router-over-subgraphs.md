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

| | Router + subgraphs | Subagents as tools |
| --- | --- | --- |
| LLM calls for a simple add | 3 | 4 |
| Routing eval | 38/38 after rule fixes | 34/38 first-call only, 37/38 full path (two runs) |
| Follow-ups ("yes", "32") | Needed an explicit rule and conversation context | Worked without extra code |
| Next step depends on a result | Cannot: plans before any result | Handles it |
| Specialist's exact wording | Reaches the user | Reworded by the supervisor; one run dropped an assumed city |
| Guaranteed steps | Fixed edges | Only code inside a tool |

Both scores were measured on the cases the rules were tuned on; a held-out set
is required before treating them as baselines. The comparison code is in
`experiments/subagents_as_tools/` (roadmap M0.5), which updates this table with
its measured numbers.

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
