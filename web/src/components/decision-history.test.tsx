import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import type { Approval } from '@/lib/types'
import { DecisionList } from './decision-history'

const coffee = { id: 9, amount: 4, category: 'meals', description: 'coffee', date: '2026-11-02' }

const rejected: Approval = {
  thread_id: 't1',
  tool_call_id: 'c1',
  decision: 'reject',
  reason: 'Needed for the claim',
  expense_ids: [9, 99],
  expenses: [coffee],
  decided_at: '2026-11-03T15:02:00+00:00',
}

const render = (approvals: Approval[], threads = [{ thread_id: 't1', title: 'Add 4 for coffee', updated_at: '' }]) =>
  renderToStaticMarkup(<DecisionList approvals={approvals} threads={threads} onOpen={() => {}} />)

it('shows the decision, the expenses, the ids that were not found and the reason', () => {
  const html = render([rejected])

  expect(html).toContain('Rejected')
  expect(html).toContain('$4.00')
  expect(html).toContain('coffee · meals · 2 Nov')
  expect(html).toContain('#99')
  expect(html.match(/not found/g)).toHaveLength(1)
  expect(html).toContain('Needed for the claim')
})

it('links to the conversation only while it exists', () => {
  expect(render([rejected])).toMatch(/<button[^>]*>.*Add 4 for coffee/)

  const html = render([rejected], [])
  expect(html).toContain('a deleted conversation')
  expect(html).not.toContain('<button')
})

it('says so when there are no decisions', () => {
  expect(render([])).toContain('No decisions yet. When you approve or reject a delete, it shows here.')
})
