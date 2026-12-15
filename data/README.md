# Data

Sample data for Halden & Co. Eval datasets live in `evals/datasets/`.

| File | Contents |
|---|---|
| `policy/expense_policy.md` | The expense policy, version 3.2, effective 1 July 2026. Sections are numbered (`3.1`, `10.2`); section 13 is the change log. Source for policy answers and policy rules. |
| `seed/employees.json` | 12 employees: id, name, email, department, title, home city, manager. |
| `seed/team_expenses.json` | 371 expenses for all employees, 1 August to 16 November 2026. |
| `seed/expenses_e1001.json` | The 76 expenses in `team_expenses.json` that belong to E1001. |

## Default employee

Until login exists, the assistant acts for **E1001, Priya Sharma**, Account Executive in Sales,
based in Chicago (a Tier 2 city). Her manager is E1004. `CURRENT_EMPLOYEE_ID` is required, and `.env.example`
sets it to E1001.

## Expense record

| Field | Type | Set by | Notes |
|---|---|---|---|
| `id` | int | code | Unique across all employees |
| `employee_id` | str | code | From the session, never from the model |
| `amount` | number | model | Greater than 0 |
| `category` | str | model | `meals`, `travel`, `lodging`, `client_entertainment`, `office_supplies`, `software`, `training`, `other` |
| `description` | str | model | Includes client names and approvals |
| `date` | `YYYY-MM-DD` | model | When the money was spent |
| `city` | str | model | Defaults to the employee's home city |
| `attendees` | int | model | People covered, including the employee; at least 1 |
| `has_receipt` | bool | model | Required for amounts of 25 or more |
| `submitted_on` | `YYYY-MM-DD` | code | The day the expense was recorded |
| `meal` | str | model | `breakfast`, `lunch`, `dinner`; required for meals |
| `has_alcohol` | bool | model | Default false |
| `working_late` | bool | model | Dinner because of a late deadline; default false |
| `approved_by` | str | model | `manager`, `department_head`, `director`, `vp`, `it`; empty if none |
| `item_type` | str | model | Items with their own rule, such as `gym_membership` or `hotel_extra`; empty otherwise |
