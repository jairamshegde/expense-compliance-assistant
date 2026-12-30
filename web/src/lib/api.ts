import { parseEvents } from './sse'
import type { Approval, Profile, Provider, StreamEvent, Thread, ThreadSummary } from './types'

/** Every API route lives under this prefix. `/health` stays at the root. */
export const API_BASE = '/api/v1'

/** `fetch`, plus a `window` event `unauthorized` on 401 so the app can show the login form. */
async function apiFetch(...args: Parameters<typeof fetch>): Promise<Response> {
  const response = await fetch(...args)
  if (response.status === 401) window.dispatchEvent(new Event('unauthorized'))
  return response
}

/** Logs in; the server sets the session cookie. Throws the server's message when refused. */
export async function login(username: string, password: string): Promise<void> {
  const response = await apiFetch(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!response.ok) throw new Error(await errorText(response))
}

export async function logout(): Promise<void> {
  await apiFetch(`${API_BASE}/auth/logout`, { method: 'POST' })
}

/** Deletes the session's conversations and restores the sample expenses. */
export async function resetSandbox(): Promise<void> {
  const response = await apiFetch(`${API_BASE}/reset`, { method: 'POST' })
  if (!response.ok) throw new Error(await errorText(response))
}

/** The presenter acts as another employee; the server sets a new session cookie. */
export async function switchEmployee(employeeId: string): Promise<void> {
  const response = await apiFetch(`${API_BASE}/auth/employee`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ employee_id: employeeId }),
  })
  if (!response.ok) throw new Error(await errorText(response))
}

/** The presenter moves new conversations to the fallback model, or back. Existing
 * conversations stay on the model they started with. The server sets a new session cookie. */
export async function switchProvider(provider: Provider): Promise<void> {
  const response = await apiFetch(`${API_BASE}/auth/provider`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ provider }),
  })
  if (!response.ok) throw new Error(await errorText(response))
}

/** The published demo login, set at build time. Null when the build sets none. */
export function demoCredentials(): { username: string; password: string } | null {
  const username = import.meta.env.VITE_DEMO_USERNAME
  const password = import.meta.env.VITE_DEMO_PASSWORD
  return username && password ? { username, password } : null
}

/** Posts to /chat or /resume and passes each event on as it arrives. The thread id comes from
 * the response header, before any event. Aborting the signal stops the request and the run. */
export async function streamRun(
  path: '/chat' | '/resume',
  body: object,
  handlers: { onThread: (threadId: string) => void; onEvent: (event: StreamEvent) => void },
  signal: AbortSignal,
): Promise<void> {
  const response = await apiFetch(`${API_BASE}${path}`, {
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

/** The logged-in profile, or null when there is no valid session. */
export async function getProfile(): Promise<Profile | null> {
  const response = await apiFetch(`${API_BASE}/me`)
  if (response.status === 401) return null
  if (!response.ok) throw new Error(await errorText(response))
  return response.json()
}

/** The employee's delete decisions, newest first. */
export const listApprovals = () => getJson<Approval[]>(`${API_BASE}/approvals`)

export const listThreads = () => getJson<ThreadSummary[]>(`${API_BASE}/threads`)

/** The saved conversation, or null when the server no longer has it. */
export async function getThread(threadId: string): Promise<Thread | null> {
  const response = await apiFetch(`${API_BASE}/threads/${threadId}`)
  if (response.status === 404) return null
  if (!response.ok) throw new Error(await errorText(response))
  return response.json()
}

export async function renameThread(threadId: string, title: string): Promise<void> {
  const response = await apiFetch(`${API_BASE}/threads/${threadId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title }),
  })
  if (!response.ok) throw new Error(await errorText(response))
}

export async function deleteThread(threadId: string): Promise<void> {
  const response = await apiFetch(`${API_BASE}/threads/${threadId}`, { method: 'DELETE' })
  if (!response.ok) throw new Error(await errorText(response))
}

async function getJson<T>(path: string): Promise<T> {
  const response = await apiFetch(path)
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
