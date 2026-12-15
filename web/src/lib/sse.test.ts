import { describe, expect, it } from 'vitest'
import { parseEvents } from './sse'

describe('parseEvents', () => {
  it('returns complete events and keeps a partial one for later', () => {
    const text = 'event: route\ndata: {"agents": ["expense_agent"]}\n\nevent: token\ndata: {"id": "r1", "te'

    const { events, rest } = parseEvents(text)

    expect(events).toEqual([{ name: 'route', data: { agents: ['expense_agent'] } }])
    expect(rest).toBe('event: token\ndata: {"id": "r1", "te')
  })

  it('reads an event split across two chunks', () => {
    const first = parseEvents('event: token\ndata: {"id": "r1", "te')
    const second = parseEvents(first.rest + 'xt": "Hi"}\n\nevent: done\ndata: {}\n\n')

    expect(second.events).toEqual([
      { name: 'token', data: { id: 'r1', text: 'Hi' } },
      { name: 'done', data: {} },
    ])
    expect(second.rest).toBe('')
  })
})
