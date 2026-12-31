/**
 * Local-only, in-memory fixture for manual browser smoke tests.
 * Run after `npm --prefix frontend run build`:
 *   node frontend/tests/mock-chat-server.mjs
 * Never use this mock as a real backend.
 */
import http from 'node:http'
import { readFile } from 'node:fs/promises'
import { dirname, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { randomUUID } from 'node:crypto'

const dist = resolve(dirname(fileURLToPath(import.meta.url)), '../dist')
const user = { id: 'mock-user', email: 'mock@example.test', display_name: 'Mock User', role: 'user' }
const threads = new Map()
const streamDelay = Math.max(1000, Math.min(60000, Number(process.env.MOCK_STREAM_DELAY_MS) || 3000))
const json = (res, status, body) => {
  res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
  res.end(JSON.stringify(body))
}
const readJson = async (req) => {
  let body = ''
  for await (const chunk of req) {
    body += chunk
    if (body.length > 100000) throw new Error('Request too large')
  }
  return JSON.parse(body || '{}')
}

const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://localhost')
    const path = url.pathname
    if (path === '/api/auth/refresh' && req.method === 'POST') return json(res, 200, { access_token: 'mock-token' })
    if (path === '/api/auth/me' && req.method === 'GET') return json(res, 200, { user })
    if (path === '/api/auth/logout' && req.method === 'POST') return json(res, 200, { ok: true })
    if (path === '/api/llm/providers' && req.method === 'GET') {
      return json(res, 200, { providers: [
        { provider: 'vertex_dev', models: ['gemini-3.5-flash'], configured: true },
        { provider: 'gemini', models: ['mock-model'], configured: true },
      ] })
    }
    if (path === '/api/chat/threads' && req.method === 'GET') {
      return json(res, 200, { threads: [...threads.values()].map(({ messages, runs, ...thread }) => thread) })
    }
    if (path === '/api/chat/threads' && req.method === 'POST') {
      const body = await readJson(req)
      const now = new Date().toISOString()
      const thread = { id: randomUUID(), title: body.title || 'New chat', revision: 0, created_at: now, updated_at: now, messages: [], runs: new Map() }
      threads.set(thread.id, thread)
      const { messages, runs, ...summary } = thread
      return json(res, 201, summary)
    }
    const streamMatch = path.match(/^\/api\/chat\/threads\/([^/]+)\/runs\/([^/]+)\/(cancel|events\/stream)$/)
    if (streamMatch) {
      const thread = threads.get(streamMatch[1])
      const run = thread?.runs.get(streamMatch[2])
      if (!run) return json(res, 404, { error: { message: 'Run not found.' } })
      if (streamMatch[3] === 'cancel' && req.method === 'POST') {
        if (run.status === 'running') {
          run.status = 'cancelled'
          run.events.push({ type: 'cancelled', payload: {} })
        }
        return json(res, 200, { run })
      }
      if (streamMatch[3] === 'events/stream' && req.method === 'GET') {
        res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' })
        let cursor = Number(url.searchParams.get('after') ?? -1)
        const sendEvents = () => {
          if (res.destroyed) return
          while (cursor + 1 < run.events.length) {
            cursor++
            const event = run.events[cursor]
            res.write(`id: ${cursor}\nevent: run_event\ndata: ${JSON.stringify({
              v: 1, sequence: cursor, type: event.type, payload: event.payload,
              created_at: new Date().toISOString(),
            })}\n\n`)
          }
          if (run.status !== 'running') res.end()
          else setTimeout(sendEvents, 50)
        }
        sendEvents()
        return
      }
    }
    const match = path.match(/^\/api\/chat\/threads\/([^/]+)(?:\/(messages|turns|runs)(?:\/([^/]+))?)?$/)
    if (match) {
      const thread = threads.get(match[1])
      if (!thread) return json(res, 404, { error: { message: 'Thread not found.' } })
      const { messages, runs, ...summary } = thread
      if (!match[2] && req.method === 'GET') return json(res, 200, summary)
      if (!match[2] && req.method === 'PATCH') {
        const body = await readJson(req)
        if (body.revision !== thread.revision) return json(res, 409, { error: { message: 'Thread changed.' } })
        thread.title = body.title
        thread.revision++
        return json(res, 200, { ...summary, title: thread.title, revision: thread.revision })
      }
      if (!match[2] && req.method === 'DELETE') {
        threads.delete(thread.id)
        res.writeHead(204)
        return res.end()
      }
      if (match[2] === 'messages' && req.method === 'GET') {
        const after = Number(url.searchParams.get('after') ?? -1)
        const limit = Number(url.searchParams.get('limit') ?? 100)
        return json(res, 200, { messages: messages.filter((m) => m.position > after).slice(0, limit), revision: thread.revision })
      }
      if (match[2] === 'runs' && req.method === 'GET') {
        const run = runs.get(match[3])
        return run ? json(res, 200, { run, events: [] }) : json(res, 404, { error: { message: 'Run not found.' } })
      }
      if (match[2] === 'turns' && match[3] === 'stream' && req.method === 'POST') {
        const body = await readJson(req)
        if (runs.has(body.run_id)) return json(res, 202, { run: runs.get(body.run_id), revision: thread.revision })
        if (body.revision !== thread.revision) return json(res, 409, { error: { message: 'Thread changed.' } })
        const now = new Date().toISOString()
        messages.push({ id: body.message_id, role: 'user', content: body.content, position: messages.length, created_at: now })
        thread.revision++
        const run = { id: body.run_id, input_message_id: body.message_id, output_message_id: null,
          provider: body.provider, model: body.model, status: 'running', error_code: null, created_at: now, updated_at: now,
          events: [{ type: 'started', payload: {} }] }
        runs.set(run.id, run)
        setTimeout(() => {
          if (run.status !== 'running') return
          run.events.push({ type: 'token', payload: { text: 'Mock streamed ' } })
        }, 100)
        setTimeout(() => {
          if (run.status !== 'running') return
          run.events.push({ type: 'token', payload: { text: 'response' } })
          const outputId = randomUUID()
          messages.push({ id: outputId, role: 'assistant', content: 'Mock streamed response', position: messages.length, created_at: now })
          thread.revision++
          run.output_message_id = outputId
          run.status = 'completed'
          run.events.push({ type: 'completed', payload: { output_message_id: outputId } })
        }, streamDelay)
        return json(res, 202, { run: { id: run.id, status: run.status }, revision: thread.revision })
      }
      if (match[2] === 'turns' && req.method === 'POST') {
        const body = await readJson(req)
        if (runs.has(body.run_id)) return json(res, 200, { run: runs.get(body.run_id), revision: thread.revision })
        if (body.revision !== thread.revision) return json(res, 409, { error: { message: 'Thread changed.' } })
        const now = new Date().toISOString()
        const outputId = randomUUID()
        messages.push({ id: body.message_id, role: 'user', content: body.content, position: messages.length, created_at: now })
        messages.push({ id: outputId, role: 'assistant', content: (match[3] === 'agent' ? 'Mock agent response: ' : 'Mock response: ') + body.content, position: messages.length, created_at: now })
        thread.revision += 2
        const run = { id: body.run_id, input_message_id: body.message_id, output_message_id: outputId, provider: body.provider, model: body.model, status: 'completed', error_code: null, created_at: now, updated_at: now }
        runs.set(run.id, run)
        return json(res, 200, { run, revision: thread.revision })
      }
    }
    if (path.startsWith('/api/')) return json(res, 404, { error: { message: 'Not found.' } })
    const relative = path === '/' ? 'index.html' : decodeURIComponent(path).replace(/^\/+/, '')
    const file = resolve(dist, relative)
    if (file !== dist && !file.startsWith(dist + sep)) return json(res, 403, { error: { message: 'Forbidden.' } })
    const data = await readFile(file)
    const type = file.endsWith('.html') ? 'text/html' : file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : file.endsWith('.png') ? 'image/png' : 'application/octet-stream'
    res.writeHead(200, { 'Content-Type': type })
    res.end(data)
  } catch {
    json(res, 500, { error: { message: 'Mock server error.' } })
  }
})
const port = Number(process.env.MOCK_PORT || 5198)
server.listen(port, '127.0.0.1', () => console.log(`Mock UI: http://127.0.0.1:${port}`))
