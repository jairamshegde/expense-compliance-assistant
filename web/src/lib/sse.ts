import type { StreamEvent } from './types'

/** Splits Server-Sent Events text into events. Returns the complete events and the text after
 * the last one, which belongs to an event that hasn't fully arrived yet. */
export function parseEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const blocks = buffer.split('\n\n')
  const rest = blocks.pop() ?? ''
  const events: StreamEvent[] = []
  for (const block of blocks) {
    let name = ''
    const data: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) name = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
    }
    if (name) events.push({ name, data: JSON.parse(data.join('\n') || '{}') } as StreamEvent)
  }
  return { events, rest }
}
