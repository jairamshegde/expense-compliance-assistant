import type { ThreadSummary } from './types'

export type ThreadGroup = { label: string; threads: ThreadSummary[] }

const LABELS = ['Today', 'Yesterday', 'Previous 7 days', 'Older'] as const

/** Chats by when they were last updated, in local days, keeping their order. Empty groups are
 * left out. */
export function groupByDate(threads: ThreadSummary[], now: Date = new Date()): ThreadGroup[] {
  const today = startOfDay(now)
  const groups = new Map<string, ThreadSummary[]>(LABELS.map((label) => [label, []]))
  for (const thread of threads) {
    const days = Math.round((today - startOfDay(new Date(thread.updated_at))) / 86_400_000)
    const label = days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : days <= 7 ? 'Previous 7 days' : 'Older'
    groups.get(label)!.push(thread)
  }
  return LABELS.map((label) => ({ label, threads: groups.get(label)! })).filter((g) => g.threads.length)
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}
