import { afterEach, describe, expect, it, vi } from 'vitest'
import { deleteThread, demoCredentials, getProfile, listApprovals, listThreads, login, resetSandbox, switchEmployee, switchProvider } from './api'

describe('api client', () => {
  const fetchMock = vi.fn()

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    fetchMock.mockReset()
  })

  /** Counts `unauthorized` events. The tests run outside a browser, so `window` is stubbed. */
  function watchUnauthorized() {
    const target = new EventTarget()
    const seen = vi.fn()
    target.addEventListener('unauthorized', seen)
    vi.stubGlobal('window', target)
    return seen
  }

  function stubFetch(body: string | null, status = 200) {
    fetchMock.mockImplementation(async () => new Response(body, { status }))
    vi.stubGlobal('fetch', fetchMock)
  }

  it('lists threads under /api/v1', async () => {
    stubFetch('[]')

    await listThreads()

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/threads')
  })

  it('lists delete decisions under /api/v1', async () => {
    stubFetch('[]')

    await listApprovals()

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/approvals')
  })

  it('reads the profile under /api/v1', async () => {
    stubFetch('{}')

    await getProfile()

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/me')
  })

  it('deletes a thread under /api/v1', async () => {
    stubFetch(null, 204)

    await deleteThread('t1')

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/threads/t1', { method: 'DELETE' })
  })

  it('posts the login as JSON', async () => {
    stubFetch('{}')

    await login('demo', 'secret-pass')

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'demo', password: 'secret-pass' }),
    })
  })

  it("throws the server's message when the login is refused", async () => {
    watchUnauthorized()
    stubFetch(JSON.stringify({ detail: 'Wrong username or password.' }), 401)

    await expect(login('demo', 'nope')).rejects.toThrow('Wrong username or password.')
  })

  it('returns no profile on 401 and announces it', async () => {
    const seen = watchUnauthorized()
    stubFetch(JSON.stringify({ detail: 'Log in to continue.' }), 401)

    expect(await getProfile()).toBeNull()
    expect(seen).toHaveBeenCalledTimes(1)
  })

  it('announces a 401 from any other call', async () => {
    const seen = watchUnauthorized()
    stubFetch(JSON.stringify({ detail: 'Log in to continue.' }), 401)

    await expect(listThreads()).rejects.toThrow('Log in to continue.')
    expect(seen).toHaveBeenCalledTimes(1)
  })

  it('has no demo login when the build sets none', () => {
    vi.stubEnv('VITE_DEMO_USERNAME', '')
    vi.stubEnv('VITE_DEMO_PASSWORD', 'secret-pass')

    expect(demoCredentials()).toBeNull()
  })

  it('reads the demo login from the build', () => {
    vi.stubEnv('VITE_DEMO_USERNAME', 'demo')
    vi.stubEnv('VITE_DEMO_PASSWORD', 'secret-pass')

    expect(demoCredentials()).toEqual({ username: 'demo', password: 'secret-pass' })
  })

  it('resets the sample data', async () => {
    stubFetch(null, 204)

    await resetSandbox()

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/reset', { method: 'POST' })
  })

  it('switches the employee', async () => {
    stubFetch('{}')

    await switchEmployee('E1003')

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/employee', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ employee_id: 'E1003' }),
    })
  })

  it("throws the server's message when the switch is refused", async () => {
    stubFetch(JSON.stringify({ detail: 'Only the presenter account can switch employees.' }), 403)

    await expect(switchEmployee('E1003')).rejects.toThrow('Only the presenter account can switch employees.')
  })

  it('switches the model for new conversations', async () => {
    stubFetch('{}')

    await switchProvider('fallback')

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/auth/provider', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ provider: 'fallback' }),
    })
  })
})
