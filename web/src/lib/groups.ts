export type DateGroup<T> = { label: string; items: T[] }

const LABELS = ['Today', 'Yesterday', 'Previous 7 days', 'Older'] as const

/** Items by the timestamp `dateOf` returns, in local days, keeping their order. Empty groups are
 * left out. */
export function groupByDate<T>(items: T[], dateOf: (item: T) => string, now: Date = new Date()): DateGroup<T>[] {
  const today = startOfDay(now)
  const groups = new Map<string, T[]>(LABELS.map((label) => [label, []]))
  for (const item of items) {
    const days = Math.round((today - startOfDay(new Date(dateOf(item)))) / 86_400_000)
    const label = days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : days <= 7 ? 'Previous 7 days' : 'Older'
    groups.get(label)!.push(item)
  }
  return LABELS.map((label) => ({ label, items: groups.get(label)! })).filter((g) => g.items.length)
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}
