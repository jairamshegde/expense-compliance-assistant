# ADR-0004: Policy check on every add

Status: Accepted · Date: 2026-12-15

## Context

Every new expense is checked against the Halden & Co policy when it is saved. Invariant 5 says
numbers come from code: the LLM never decides whether an expense breaks a rule.

Many rules depend on facts that today live only in free text. The meal limits (3.1) need the
meal: breakfast, lunch or dinner. The alcohol rule (3.5) needs to know whether there was alcohol.
Approvals (4.1, 5.4, 8.1, 9.1) and the never-reimbursed items (gym, gift cards, minibar,
parking tickets) all come from what the user said, not from a field.

The labelled set `evals/datasets/policy_checks.json` covers all 371 seed expenses: 338
compliant, 26 violations and 7 that need approval. Together they cite 18 sections.

## Options

| Option | How code learns the facts | Problem |
|---|---|---|
| Keyword search on the description | Code looks for "breakfast", "wine", "gym" | Misses any other wording ("food at 7am", "a beer with lunch") |
| A second LLM call after each add to judge the expense | The LLM reads the expense and returns a verdict | The LLM makes the decision; one more call per add |
| **The expense agent fills extra fields when it calls `add_expense`** | The LLM turns words into fields, as it already does for amount and category; code checks the fields | Schema change; seed data needs the new fields once |

## Decision

The LLM turns the user's words into fields, and code checks the fields.

**New fields on the expense.** All have defaults, so existing records still load.

| Field | Values | Default | Used by |
|---|---|---|---|
| `meal` | `breakfast`, `lunch`, `dinner` | none | 3.1, 3.2 |
| `has_alcohol` | true, false | false | 3.5 |
| `working_late` | true, false | false | 3.4 (b) |
| `approved_by` | `manager`, `department_head`, `director`, `vp`, `it` | none | 3.4 (c), 4.1, 5.4, 7.1, 8.1, 9.1 |
| `item_type` | `business_class_flight`, `equipment`, `gift_card`, `gym_membership`, `hotel_extra`, `personal_subscription`, `travel_penalty` | none | 4.1, 4.3, 6.2, 7.2, 8.2, 11 |

`add_expense` rejects a `meals` expense without `meal`, and tells the model to ask the user. This
follows the receipt rule: when a missing fact changes the check, the tool asks instead of
guessing. For the same reason it rejects a dinner in the home city until the model passes
`working_late`, true or false, unless the department head approved it. There is no update tool, so
a home-city dinner saved without the question can't be corrected later.

**Rules.** `expenses/rules.py` has one function per rule. Each takes the new expense, the employee
and the employee's expenses saved before it, and returns a list of findings. A finding has a
section id, a verdict (`violation` or `needs_approval`) and a message with the computed numbers,
such as "38.00 per person, dinner limit 25 (Tier 2)". The overall verdict of an expense is the
most serious one among its findings, or `compliant` when there are none. Limits are Python
constants tagged with their section ids. A test checks that every cited section exists in the
policy document.

| Section | Rule | Verdict |
|---|---|---|
| 3.1 | Meal over its per-person limit for the city tier | violation |
| 3.2 | Meals on a travel day over the daily cap (140 or 100), counting earlier meals that day | violation |
| 3.4 | Meal in the home city, unless working late (dinner) or a team event approved by the department head | violation |
| 3.5 | Alcohol with a meal outside client entertainment | violation |
| 4.1 | Business-class flight without VP approval | needs_approval |
| 4.3 | Fines, parking tickets, lounges, self-bought upgrades | violation |
| 5.2 | Client entertainment over 150 or 120 per person | violation |
| 5.4 | Client entertainment over 500 in total without director approval | needs_approval |
| 6.1 | Lodging over 300 or 180 per night | violation |
| 6.2 | Minibar, in-room movies, spa, hotel gym | violation |
| 7.1 | Office supplies over 100 in the month without manager approval, counting earlier ones; equipment over 300 is left out, since 7.2 bars it | needs_approval |
| 7.2 | Equipment over 300 | violation |
| 8.1 | Software without IT approval | needs_approval |
| 8.2 | Personal subscription | violation |
| 9.1 | Training over 500 without manager approval | needs_approval |
| 10.1 | 25 or more without a receipt | needs_approval |
| 10.2 | Submitted 31 to 60 days after: needs_approval. More than 60: violation | as stated |
| 10.3 | Same amount, date and description as an earlier expense | violation |
| 11 | Gym memberships, gift cards, alcohol outside meals and client entertainment | violation |

When an expense is never reimbursed (3.4, 4.3, 6.2, 8.2, 11), the limit and approval rules skip
it, since no approval can make it payable. The deadline, receipt and duplicate rules still run.

Section 2.3 decides the tier: the five Tier 1 cities, case ignored; every other city is Tier 2.

**Where the check runs.** Inside `add_expense`, after the expense is saved. The result carries
the findings and the full text of each cited section, taken from the policy document by section
id. The assistant explains them in the same reply as the save confirmation. Every route that adds
an expense reaches this tool, so a two-agent request is checked too (invariant 8).

The cited sections are also shown to the user from code, as a "cited" line under the reply, as
for policy answers. The supervisor clears citations before each agent runs, so a reply never
shows an earlier reply's sections.

**Not covered yet.** These rules need facts the expense doesn't record, or a yearly history:
tips (3.3), flight length (4.1 economy rule), rental car class and mileage (4.2), client name and
company (5.1), drinks per person (5.3), client gifts per year (5.5), laundry (6.3), the training
cap and retakes (9.2, 9.3), and missing-receipt declarations per quarter (10.1). None of them
appears in the labelled set.

## Evaluation

The suite `policy_checks` measures the two halves separately.

| Part | What it checks | Data | Target | Cost |
|---|---|---|---|---|
| Rules | Code verdicts against labels, per expense | 371 seed expenses with the new fields filled | Recall ≥ 98%, precision ≥ 90% | None |
| Fields and explanation | The agent fills the new fields from varied wording, and the reply cites the expected section | New cases in `evals/datasets/policy_fields.jsonl` | Fields correct ≥ 95% | Paid LLM calls |

Recall and precision count `violation` and `needs_approval` alike as a warning. Section matches
are reported next to them, but do not gate.

The seed records get the new fields once, checked by hand. The rules part then measures the rules
given correct fields; the second part measures how well the agent fills those fields.

**Results** (one run each, `gpt-6-luna`, 2026-12-15). Rules: recall 33/33, precision 33/33, and
all 33 warnings cite the labelled sections. Fields, 26 cases and 140 fields, before and after the
home-city dinner question:

| | Fields correct | Cases with every field right | Replies naming the expected sections | Cost |
|---|---|---|---|---|
| Without the question | 99.3% | 25/26 | 16/16 | $0.0045 |
| With the question | 100% | 26/26 | 16/16 | $0.0047 |

Without it, the agent saved a Chicago dinner without asking about working late, and the reply
cited 3.4 for a dinner that may have been payable.

## Consequences

- **The agent's field filling becomes the weak point.** A missed `meal` or `item_type` hides a
  violation, and the rules part cannot see it. The second part of the suite exists for this.
- **The descriptions in the seed data follow fixed patterns.** Cases in `policy_fields.jsonl`
  use other wording on purpose.
- **Findings are not stored.** They are computed when the expense is saved. Flagged-claim
  resolution (M11.3) needs stored findings; that waits for Postgres (M3).
- **Descriptions still reach the LLM** in the tool result, including the injected instruction in
  one seed expense. Injection defence is M9.1.
