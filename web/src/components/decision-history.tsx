import { useEffect, useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { listApprovals } from '@/lib/api'
import { groupByDate } from '@/lib/groups'
import type { Approval, ThreadSummary } from '@/lib/types'

type Props = {
  threads: ThreadSummary[]
  onOpen: (threadId: string) => void
}

/** The employee's own delete decisions, read-only. Loaded each time the page opens. */
export function DecisionHistory({ threads, onOpen }: Props) {
  // null while loading.
  const [approvals, setApprovals] = useState<Approval[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listApprovals()
      .then(setApprovals)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
  }, [])

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-3xl px-4 py-8">
        <h1 className="text-2xl font-medium tracking-tight">Decision history</h1>
        <p className="text-muted-foreground mt-1 mb-8 text-sm">Every delete you approved or rejected.</p>
        {error && (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        )}
        {approvals && <DecisionList approvals={approvals} threads={threads} onOpen={onOpen} />}
      </div>
    </div>
  )
}

export function DecisionList({ approvals, threads, onOpen }: Props & { approvals: Approval[] }) {
  if (approvals.length === 0) {
    return (
      <p className="text-muted-foreground text-sm">
        No decisions yet. When you approve or reject a delete, it shows here.
      </p>
    )
  }
  return (
    <div className="space-y-8">
      {groupByDate(approvals, (a) => a.decided_at).map((group) => (
        <section key={group.label}>
          <h2 className="text-muted-foreground mb-2 text-xs font-medium">{group.label}</h2>
          <ul className="space-y-3">
            {group.items.map((approval) => (
              <DecisionCard
                key={`${approval.thread_id}-${approval.tool_call_id}`}
                approval={approval}
                timeOnly={group.label === 'Today' || group.label === 'Yesterday'}
                thread={threads.find((t) => t.thread_id === approval.thread_id)}
                onOpen={onOpen}
              />
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

type CardProps = {
  approval: Approval
  /** The group names the day, so the card shows only the time. */
  timeOnly: boolean
  /** Undefined once the conversation is deleted. */
  thread: ThreadSummary | undefined
  onOpen: (threadId: string) => void
}

function DecisionCard({ approval, timeOnly, thread, onOpen }: CardProps) {
  const found = new Set(approval.expenses.map((e) => e.id))
  const missing = approval.expense_ids.filter((id) => !found.has(id))
  const approved = approval.decision === 'approve'

  return (
    <li className="border-border rounded-xl border p-4 text-sm">
      <div className="mb-2 flex items-center justify-between">
        <Badge
          variant={approved ? 'secondary' : 'destructive'}
          className={approved ? 'bg-green-600/10 text-green-700 dark:bg-green-500/20 dark:text-green-400' : undefined}
        >
          {approved ? 'Approved' : 'Rejected'}
        </Badge>
        <time dateTime={approval.decided_at} className="text-muted-foreground text-xs">
          {formatDecidedAt(approval.decided_at, timeOnly)}
        </time>
      </div>
      <ul className="space-y-1">
        {approval.expenses.map((e) => (
          <li key={e.id} className="flex gap-3">
            <span className="text-muted-foreground w-14 shrink-0">#{e.id}</span>
            <span className="w-20 shrink-0 tabular-nums">${e.amount.toFixed(2)}</span>
            <span className="min-w-0 break-words">{`${e.description} · ${e.category} · ${formatDay(e.date)}`}</span>
          </li>
        ))}
        {missing.map((id) => (
          <li key={`missing-${id}`} className="text-muted-foreground flex gap-3">
            <span className="w-14 shrink-0">#{id}</span>
            <span>not found</span>
          </li>
        ))}
      </ul>
      {approval.reason && <p className="mt-2 break-words">Reason: “{approval.reason}”</p>}
      <p className="text-muted-foreground mt-2 flex min-w-0 items-center gap-1">
        <span className="shrink-0">From:</span>
        {thread ? (
          <Button variant="link" className="h-auto min-w-0 shrink p-0" onClick={() => onOpen(thread.thread_id)}>
            <span className="truncate">{thread.title}</span>
            <ArrowRight />
          </Button>
        ) : (
          <span>a deleted conversation</span>
        )}
      </p>
    </li>
  )
}

function formatDecidedAt(iso: string, timeOnly: boolean): string {
  const date = new Date(iso)
  return timeOnly
    ? date.toLocaleTimeString('en-GB', { timeStyle: 'short' })
    : date.toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' })
}

/** An expense date has no time. Without one, `Date` reads it as UTC and can show the day before. */
function formatDay(date: string): string {
  return new Date(`${date}T00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}
