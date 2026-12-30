// Shapes of the API's events and responses. See src/expense_compliance/conversations/events.py.

export type Citation = { section_id: string; title: string; text: string }

export type Expense = {
  id: number
  amount: number
  category: string
  description: string
  date: string
}

export type PendingDeletes = {
  deletes: { tool_call_id: string; expenses: Expense[]; not_found: number[] }[]
}

export type StreamEvent =
  | { name: 'route'; data: { agents: string[] } }
  | { name: 'tool_call'; data: { id: string; name: string; args: Record<string, unknown> } }
  | { name: 'tool_result'; data: { id: string; name: string; content: unknown } }
  | { name: 'token'; data: { id: string; text: string } }
  | { name: 'citations'; data: { citations: Citation[] } }
  | { name: 'interrupt'; data: PendingDeletes }
  | { name: 'error'; data: { message: string } }
  /** A limit stopped the turn before it ran. */
  | { name: 'limit'; data: { which: 'turns' | 'daily_tokens'; message: string } }
  | { name: 'done'; data: Record<string, never> }

export type ThreadSummary = { thread_id: string; title: string; updated_at: string }

export type Thread = {
  thread_id: string
  title: string
  messages: { role: 'user' | 'assistant'; text: string }[]
  citations: Citation[]
  interrupt: PendingDeletes | null
}

/** A delete decision from the audit trail. */
export type Approval = {
  thread_id: string
  tool_call_id: string
  decision: 'approve' | 'reject'
  reason: string | null
  /** Every id the delete asked for, found or not. */
  expense_ids: number[]
  /** The expenses found, as they were at the decision. */
  expenses: Expense[]
  decided_at: string
}

/** Which of the account's models new conversations use. */
export type Provider = 'primary' | 'fallback'

export type Profile = {
  username: string
  tier: 'demo' | 'presenter'
  employee_id: string
  name: string
  title: string
  model: string | null
  /** Chat messages left in this session. Null when the account has no limit. */
  turns_left: number | null
  provider: Provider
  /** True when the presenter can switch to a fallback model. */
  fallback_available: boolean
  /** The employees this account can switch to. Empty except for the presenter. */
  employees: { employee_id: string; name: string }[]
}
