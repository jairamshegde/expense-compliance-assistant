import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { PendingDeletes } from '@/lib/types'

type Props = {
  pending: PendingDeletes
  decision?: 'approve' | 'reject'
  onDecide: (decision: 'approve' | 'reject', reason?: string) => void
}

/** The expenses a delete would remove, with approve and reject. A reject may give a reason. */
export function ApprovalCard({ pending, decision, onDecide }: Props) {
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const expenses = pending.deletes.flatMap((d) => d.expenses)
  const missing = pending.deletes.flatMap((d) => d.not_found)

  return (
    <div className="border-border rounded-xl border p-4 text-sm">
      <p className="mb-2 font-medium">Delete {expenses.length === 1 ? 'this expense' : `these ${expenses.length} expenses`}?</p>
      <ul className="text-muted-foreground mb-3 space-y-1">
        {expenses.map((e) => (
          <li key={e.id}>
            #{e.id}: {e.amount.toFixed(2)} for {e.description} ({e.category}) on {e.date}
          </li>
        ))}
        {missing.map((id) => (
          <li key={`missing-${id}`}>#{id}: not found</li>
        ))}
      </ul>
      {decision ? (
        <p className="text-muted-foreground">{decision === 'approve' ? 'Approved.' : 'Rejected.'}</p>
      ) : rejecting ? (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            onDecide('reject', reason.trim() || undefined)
          }}
        >
          <Input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason (optional)" />
          <Button type="submit" variant="outline">
            Reject
          </Button>
          <Button type="button" variant="ghost" onClick={() => setRejecting(false)}>
            Cancel
          </Button>
        </form>
      ) : (
        <div className="flex gap-2">
          <Button onClick={() => onDecide('approve')}>Approve</Button>
          <Button variant="outline" onClick={() => setRejecting(true)}>
            Reject
          </Button>
        </div>
      )}
    </div>
  )
}
