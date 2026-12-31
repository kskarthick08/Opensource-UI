import { test } from 'node:test'
import assert from 'node:assert/strict'
import { consumeRunEvents } from '../src/services/run-events.ts'

const encoder = new TextEncoder()

function frame(sequence, type = 'started', payload = {}) {
  return `id: ${sequence}\r\nevent: run_event\r\ndata: ${JSON.stringify({
    v: 1, sequence, type, payload, created_at: '2026-01-01T00:00:00Z',
  })}\r\n\r\n`
}

function streamBytes(bytes, step = bytes.length || 1) {
  let index = 0
  return new ReadableStream({
    pull(controller) {
      if (index >= bytes.length) return controller.close()
      controller.enqueue(bytes.slice(index, index + step))
      index += step
    },
  })
}

test('parses fragmented UTF-8 and CRLF frames in sequence', async () => {
  const input = ': heartbeat\r\n\r\n' + frame(0, 'started', { text: 'café' }) + frame(1, 'completed')
  const events = []
  const cursor = await consumeRunEvents(streamBytes(encoder.encode(input), 1), (event) => events.push(event))
  assert.equal(cursor, 1)
  assert.deepEqual(events.map((event) => event.type), ['started', 'completed'])
  assert.equal(events[0].payload.text, 'café')
})

test('skips replayed events and resumes from cursor', async () => {
  const events = []
  const cursor = await consumeRunEvents(
    streamBytes(encoder.encode(frame(1) + frame(2, 'completed')), 7),
    (event) => events.push(event),
    1,
  )
  assert.equal(cursor, 2)
  assert.deepEqual(events.map((event) => event.sequence), [2])
})

test('rejects gaps, malformed frames and incomplete streams', async () => {
  for (const input of [
    frame(2),
    'id: 0\nevent: run_event\ndata: {"v":1}\n\n',
    'id: 0\nevent: run_event\ndata: {}',
    'event: error\ndata: {"code":"session_expired"}\n\n',
  ]) {
    await assert.rejects(consumeRunEvents(streamBytes(encoder.encode(input), 3), () => {}))
  }
})

test('delivers complete events before reporting an interrupted frame', async () => {
  const events = []
  const input = frame(0, 'started') + 'id: 1\nevent: run_event\ndata: {"v":'
  await assert.rejects(
    consumeRunEvents(streamBytes(encoder.encode(input), 4), (event) => events.push(event)),
    /Incomplete/,
  )
  assert.deepEqual(events.map((event) => event.sequence), [0])
})

test('rejects oversized frames', async () => {
  const input = 'data: ' + 'x'.repeat(128 * 1024 + 1)
  await assert.rejects(consumeRunEvents(streamBytes(encoder.encode(input), 1024), () => {}), /too large/)
})
