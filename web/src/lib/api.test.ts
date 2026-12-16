import { afterEach, describe, expect, it, vi } from 'vitest'
import { deleteThread, getProfile, listThreads } from './api'

describe('api client', () => {
  const fetchMock = vi.fn()

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  function stubFetch(body: string | null, status = 200) {
    fetchMock.mockImplementation(async () => new Response(body, { status }))
    vi.stubGlobal('fetch', fetchMock)
  }

  it('lists threads under /api/v1', async () => {
    stubFetch('[]')

    await listThreads()

    expect(fetchMock).toHaveBeenCalledWith('/api/v1/threads')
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
})
