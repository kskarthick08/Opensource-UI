/** Parser for versioned, persisted run lifecycle events. */

export interface RunEvent {
  v: 1
  sequence: number
  type: string
  payload: Record<string, unknown>
  created_at: string
}

const MAX_FRAME_LENGTH = 128 * 1024

export async function consumeRunEvents(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: RunEvent) => void,
  after = -1,
): Promise<number> {
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  let buffer = ''
  let cursor = after
  let finished = false

  function parseFrame(frame: string): void {
    let id: string | undefined
    let kind = 'message'
    const data: string[] = []
    for (const line of frame.split('\n')) {
      if (!line || line.startsWith(':')) continue
      const colon = line.indexOf(':')
      const field = colon === -1 ? line : line.slice(0, colon)
      const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
      if (field === 'id') id = value
      else if (field === 'event') kind = value
      else if (field === 'data') data.push(value)
    }
    if (!data.length) return
    if (kind === 'error') throw new Error('Run event stream ended due to an authorization or run error.')
    if (kind !== 'run_event') throw new Error('Unexpected run event type.')
    const value: unknown = JSON.parse(data.join('\n'))
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Invalid run event.')
    const event = value as Record<string, unknown>
    if (event.v !== 1 || !Number.isSafeInteger(event.sequence) || (event.sequence as number) < 0 ||
        id !== String(event.sequence) || typeof event.type !== 'string' || !event.type ||
        typeof event.created_at !== 'string' || !event.payload ||
        typeof event.payload !== 'object' || Array.isArray(event.payload)) {
      throw new Error('Invalid run event.')
    }
    const sequence = event.sequence as number
    if (sequence <= cursor) return
    if (sequence !== cursor + 1) throw new Error('Run event sequence gap.')
    onEvent(event as unknown as RunEvent)
    cursor = sequence
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      buffer = buffer.replace(/\r\n/g, '\n')
      let boundary: number
      while ((boundary = buffer.indexOf('\n\n')) !== -1) {
        if (boundary > MAX_FRAME_LENGTH) throw new Error('Run event frame is too large.')
        parseFrame(buffer.slice(0, boundary))
        buffer = buffer.slice(boundary + 2)
      }
      if (buffer.length > MAX_FRAME_LENGTH) throw new Error('Run event frame is too large.')
      if (done) {
        if (buffer.trim()) throw new Error('Incomplete run event frame.')
        finished = true
        return cursor
      }
    }
  } finally {
    if (!finished) await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
