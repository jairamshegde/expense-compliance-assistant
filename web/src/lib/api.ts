import { parseEvents } from './sse'
import type { Profile, StreamEvent, Thread, ThreadSummary } from './types'

/** Every API route lives under this prefix. `/health` stays at the root. */
export const API_BASE = '/api/v1'

/** Posts to /chat or /resume and passes each event on as it arrives. The thread id comes from
 * the response header, before any event. Aborting the signal stops the request and the run. */
export async function streamRun(
  path: '/chat' | '/resume',
  body: object,
  handlers: { onThread: (threadId: string) => void; onEvent: (event: StreamEvent) => void },
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  })
  if (!response.ok || !response.body) throw new Error(await errorText(response))
  const threadId = response.headers.get('X-Thread-Id')
  if (threadId) handlers.onThread(threadId)

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    const { events, rest } = parseEvents(buffer + value)
    buffer = rest
    events.forEach(handlers.onEvent)
  }
}

export const getProfile = () => getJson<Profile>(`${API_BASE}/me`)
export const listThreads = () => getJson<ThreadSummary[]>(`${API_BASE}/threads`)

/** The saved conversation, or null when the server no longer has it. */
export async function getThread(threadId: string): Promise<Thread | null> {
  const response = await fetch(`${API_BASE}/threads/${threadId}`)
  if (response.status === 404) return null
  if (!response.ok) throw new Error(await errorText(response))
  return response.json()
}

export async function renameThread(threadId: string, title: string): Promise<void> {
  const response = await fetch(`${API_BASE}/threads/${threadId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  })
  if (!response.ok) throw new Error(await errorText(response))
}

export async function deleteThread(threadId: string): Promise<void> {
  const response = await fetch(`${API_BASE}/threads/${threadId}`, { method: 'DELETE' })
  if (!response.ok) throw new Error(await errorText(response))
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path)
  if (!response.ok) throw new Error(await errorText(response))
  return response.json()
}

/** FastAPI's `detail` when it is a sentence, otherwise a generic message. */
async function errorText(response: Response): Promise<string> {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return body.detail
  } catch {
    // Not JSON.
  }
  return `The request failed (${response.status}).`
}
