import { expect, it } from 'vitest'
import { groupByDate } from './groups'

const thread = (id: string, updated: Date) => ({ thread_id: id, title: id, updated_at: updated.toISOString() })

it('groups chats by local day and drops empty groups', () => {
  const now = new Date(2026, 11, 15, 9, 0)
  const threads = [
    thread('a', new Date(2026, 11, 15, 8, 0)),
    thread('b', new Date(2026, 11, 14, 23, 0)),
    thread('c', new Date(2026, 11, 9, 12, 0)),
    thread('d', new Date(2026, 10, 1, 12, 0)),
  ]

  const updated = (t: { updated_at: string }) => t.updated_at
  expect(groupByDate(threads, updated, now).map((g) => [g.label, g.items.map((t) => t.thread_id)])).toEqual([
    ['Today', ['a']],
    ['Yesterday', ['b']],
    ['Previous 7 days', ['c']],
    ['Older', ['d']],
  ])
  expect(groupByDate([thread('a', now)], updated, now).map((g) => g.label)).toEqual(['Today'])
})
