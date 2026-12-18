import { describe, expect, it } from 'vitest'
import { chatReducer, emptyChat, pendingApproval, type Action, type ChatState } from './chat'
import type { StreamEvent, Thread } from './types'

const run = (state: ChatState, ...actions: Action[]) => actions.reduce(chatReducer, state)
const event = (e: StreamEvent): Action => ({ type: 'event', event: e })
const pending = { deletes: [{ tool_call_id: 'c2', expenses: [], not_found: [] }] }

describe('chatReducer', () => {
  it('builds one assistant entry from a run, joining tokens of the same reply', () => {
    const state = run(
      emptyChat,
      { type: 'send', text: 'Add 4 for coffee' },
      event({ name: 'route', data: { agents: ['expense_agent'] } }),
      event({ name: 'tool_call', data: { id: 'c1', name: 'add_expense', args: { amount: 4 } } }),
      event({ name: 'tool_result', data: { id: 'c1', name: 'add_expense', content: { added: {} } } }),
      event({ name: 'token', data: { id: 'r1', text: 'Saved' } }),
      event({ name: 'token', data: { id: 'r1', text: ' it.' } }),
      { type: 'finished' },
    )

    expect(state.streaming).toBe(false)
    expect(state.entries).toEqual([
      { role: 'user', text: 'Add 4 for coffee' },
      {
        role: 'assistant',
        items: [
          { type: 'route', agents: ['expense_agent'] },
          { type: 'tool', id: 'c1', name: 'add_expense', args: { amount: 4 }, result: { added: {} } },
          { type: 'reply', id: 'r1', text: 'Saved it.' },
        ],
      },
    ])
  })

  it('keeps two replies in one turn apart', () => {
    const state = run(
      emptyChat,
      { type: 'send', text: 'q' },
      event({ name: 'token', data: { id: 'a', text: 'Policy answer.' } }),
      event({ name: 'token', data: { id: 'b', text: 'Your total.' } }),
    )

    const items = state.entries[1].role === 'assistant' ? state.entries[1].items : []
    expect(items.map((i) => (i.type === 'reply' ? i.text : i.type))).toEqual(['Policy answer.', 'Your total.'])
  })

  it('marks the approval decided on resume and adds the rest of the run to the same entry', () => {
    let state = run(emptyChat, { type: 'send', text: 'Delete it' }, event({ name: 'interrupt', data: pending }), {
      type: 'finished',
    })
    expect(pendingApproval(state)).toEqual(pending)

    state = run(state, { type: 'resume', decision: 'reject' }, event({ name: 'token', data: { id: 'r', text: 'Kept it.' } }))

    expect(pendingApproval(state)).toBeNull()
    expect(state.entries).toHaveLength(2)
    expect(state.entries[1]).toEqual({
      role: 'assistant',
      items: [
        { type: 'approval', pending, decision: 'reject' },
        { type: 'reply', id: 'r', text: 'Kept it.' },
      ],
    })
  })

  it('records a stop and an error on the current entry', () => {
    const state = run(emptyChat, { type: 'send', text: 'q' }, { type: 'stopped' }, { type: 'failed', message: 'Oops' })

    expect(state.entries[1]).toEqual({ role: 'assistant', items: [{ type: 'stopped' }, { type: 'error', message: 'Oops' }] })
  })

  it('shows a hit limit as a notice, not an error', () => {
    const message = "You've used all 7 messages in this demo session. Log in again to start a new one."
    const state = run(
      emptyChat,
      { type: 'send', text: 'q' },
      { type: 'event', event: { name: 'limit', data: { which: 'turns', message } } },
      { type: 'event', event: { name: 'done', data: {} } },
    )

    expect(state.entries[1]).toEqual({ role: 'assistant', items: [{ type: 'limit', message }] })
  })

  it('loads a saved conversation with its citations and pending approval', () => {
    const thread: Thread = {
      thread_id: 't1',
      title: 'Coffee',
      messages: [
        { role: 'user', text: 'Add coffee' },
        { role: 'assistant', text: 'Saved.' },
        { role: 'user', text: 'Delete it' },
      ],
      citations: [{ section_id: '3.1', title: 'Meal limits', text: '...' }],
      interrupt: pending,
    }

    const state = chatReducer(emptyChat, { type: 'load', thread })

    expect(state.threadId).toBe('t1')
    expect(state.entries).toHaveLength(4)
    expect(state.entries[3]).toEqual({
      role: 'assistant',
      items: [
        { type: 'citations', citations: thread.citations },
        { type: 'approval', pending },
      ],
    })
    expect(pendingApproval(state)).toEqual(pending)
  })
})
