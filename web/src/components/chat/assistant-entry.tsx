import { Loader } from '@/components/ui/loader'
import { Message, MessageAvatar, MessageContent } from '@/components/ui/message'
import { Tool, type ToolPart } from '@/components/ui/tool'
import type { Item } from '@/lib/chat'
import { ApprovalCard } from './approval-card'
import { CitationChips } from './citation-chips'

type Props = {
  items: Item[]
  showSteps: boolean
  waiting: boolean
  onDecide: (decision: 'approve' | 'reject', reason?: string) => void
}

/** Everything one run produced, in order. Steps (route and tools) show only when asked. */
export function AssistantEntry({ items, showSteps, waiting, onDecide }: Props) {
  const visible = items.filter((item) => showSteps || (item.type !== 'route' && item.type !== 'tool'))
  return (
    <Message className="items-start">
      <MessageAvatar src="" alt="Assistant" fallback="AI" />
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        {visible.map((item, i) => (
          <AssistantItem key={i} item={item} onDecide={onDecide} />
        ))}
        {waiting && <Loader variant="typing" />}
      </div>
    </Message>
  )
}

function AssistantItem({ item, onDecide }: { item: Item; onDecide: Props['onDecide'] }) {
  switch (item.type) {
    case 'route':
      return <p className="text-muted-foreground text-xs">Routed to {item.agents.map((a) => a.replace('_', ' ')).join(', then ')}</p>
    case 'tool':
      return <Tool toolPart={toolPart(item)} />
    case 'reply':
      return (
        <MessageContent markdown className="bg-transparent p-0">
          {item.text}
        </MessageContent>
      )
    case 'citations':
      return <CitationChips citations={item.citations} />
    case 'approval':
      return <ApprovalCard pending={item.pending} decision={item.decision} onDecide={onDecide} />
    case 'error':
      return <p className="text-destructive text-sm">{item.message}</p>
    case 'limit':
      return <p className="text-muted-foreground bg-muted rounded-xl px-4 py-2.5 text-sm">{item.message}</p>
    case 'stopped':
      return <p className="text-muted-foreground text-xs">Stopped.</p>
  }
}

function toolPart(item: Extract<Item, { type: 'tool' }>): ToolPart {
  const result = item.result
  const failed = typeof result === 'object' && result !== null && 'error' in result
  return {
    type: item.name,
    toolCallId: item.id,
    input: item.args,
    state: result === undefined ? 'input-available' : failed ? 'output-error' : 'output-available',
    output: typeof result === 'object' && result !== null ? (result as Record<string, unknown>) : { message: result },
    errorText: failed ? String((result as { error: unknown }).error) : undefined,
  }
}
