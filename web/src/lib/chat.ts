import type { Citation, PendingDeletes, StreamEvent, Thread } from './types'

// A conversation is a list of entries. Each user message is followed by one assistant entry,
// which holds everything the run produced, in order: steps, replies, citations, approvals.

export type Item =
  | { type: 'route'; agents: string[] }
  | {
      type: 'tool'
      id: string
      name: string
      args: Record<string, unknown>
      result?: unknown
    }
  | { type: 'reply'; id: string; text: string }
  | { type: 'citations'; citations: Citation[] }
  | { type: 'approval'; pending: PendingDeletes; decision?: 'approve' | 'reject' }
  | { type: 'error'; message: string }
  | { type: 'limit'; message: string }
  | { type: 'stopped' }

export type Entry =
  | { role: 'user'; text: string }
  | { role: 'assistant'; items: Item[] }

export type ChatState = {
  threadId: string | null
  entries: Entry[]
  streaming: boolean
}

export type Action =
  | { type: 'send'; text: string }
  | { type: 'resume'; decision: 'approve' | 'reject' }
  | { type: 'thread'; threadId: string }
  | { type: 'event'; event: StreamEvent }
  | { type: 'failed'; message: string }
  | { type: 'stopped' }
  | { type: 'finished' }
  | { type: 'load'; thread: Thread }
  | { type: 'reset' }

export const emptyChat: ChatState = { threadId: null, entries: [], streaming: false }

export function chatReducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case 'send':
      return {
        ...state,
        streaming: true,
        entries: [...state.entries, { role: 'user', text: action.text }, { role: 'assistant', items: [] }],
      }
    case 'resume':
      return {
        ...state,
        streaming: true,
        entries: updateLastAssistant(state.entries, (items) =>
          items.map((item) =>
            item.type === 'approval' && !item.decision ? { ...item, decision: action.decision } : item,
          ),
        ),
      }
    case 'thread':
      return { ...state, threadId: action.threadId }
    case 'event':
      return { ...state, entries: updateLastAssistant(state.entries, (items) => applyEvent(items, action.event)) }
    case 'failed':
      return { ...state, entries: updateLastAssistant(state.entries, (items) => [...items, { type: 'error', message: action.message }]) }
    case 'stopped':
      return { ...state, entries: updateLastAssistant(state.entries, (items) => [...items, { type: 'stopped' }]) }
    case 'finished':
      return { ...state, streaming: false }
    case 'load':
      return loadThread(action.thread)
    case 'reset':
      return emptyChat
  }
}

/** The pending approval, if the conversation is waiting for one. */
export function pendingApproval(state: ChatState): PendingDeletes | null {
  for (const entry of state.entries) {
    if (entry.role !== 'assistant') continue
    for (const item of entry.items) {
      if (item.type === 'approval' && !item.decision) return item.pending
    }
  }
  return null
}

function applyEvent(items: Item[], event: StreamEvent): Item[] {
  switch (event.name) {
    case 'route':
      return [...items, { type: 'route', agents: event.data.agents }]
    case 'tool_call':
      return [...items, { type: 'tool', id: event.data.id, name: event.data.name, args: event.data.args }]
    case 'tool_result':
      return items.map((item) =>
        item.type === 'tool' && item.id === event.data.id ? { ...item, result: event.data.content } : item,
      )
    case 'token': {
      const last = items.at(-1)
      if (last?.type === 'reply' && last.id === event.data.id) {
        return [...items.slice(0, -1), { ...last, text: last.text + event.data.text }]
      }
      return [...items, { type: 'reply', id: event.data.id, text: event.data.text }]
    }
    case 'citations':
      return [...items, { type: 'citations', citations: event.data.citations }]
    case 'interrupt':
      return [...items, { type: 'approval', pending: event.data }]
    case 'error':
      return [...items, { type: 'error', message: event.data.message }]
    case 'limit':
      return [...items, { type: 'limit', message: event.data.message }]
    case 'done':
      return items
  }
}

function updateLastAssistant(entries: Entry[], update: (items: Item[]) => Item[]): Entry[] {
  const index = entries.findLastIndex((e) => e.role === 'assistant')
  if (index === -1) return entries
  const entry = entries[index] as Extract<Entry, { role: 'assistant' }>
  return entries.with(index, { ...entry, items: update(entry.items) })
}

/** A saved conversation: its text, the last reply's citations and any pending approval. */
function loadThread(thread: Thread): ChatState {
  const entries: Entry[] = []
  thread.messages.forEach((message, i) => {
    if (message.role === 'user') {
      entries.push({ role: 'user', text: message.text })
      return
    }
    const last = entries.at(-1)
    const reply: Item = { type: 'reply', id: `saved-${i}`, text: message.text }
    if (last?.role === 'assistant') last.items.push(reply)
    else entries.push({ role: 'assistant', items: [reply] })
  })
  const extra: Item[] = []
  if (thread.citations.length) extra.push({ type: 'citations', citations: thread.citations })
  if (thread.interrupt) extra.push({ type: 'approval', pending: thread.interrupt })
  if (extra.length) {
    if (entries.at(-1)?.role !== 'assistant') entries.push({ role: 'assistant', items: [] })
    ;(entries.at(-1) as Extract<Entry, { role: 'assistant' }>).items.push(...extra)
  }
  return { threadId: thread.thread_id, entries, streaming: false }
}
