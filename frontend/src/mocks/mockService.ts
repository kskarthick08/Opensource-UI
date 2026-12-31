import { API_PATHS } from '../config/api'
import type { Message, Thread, ThreadSummary } from '../services/api'
import { mockDocuments, mockMemories, mockModel, mockReply, mockThreads, mockUser } from './mockData'

/** Mock by default in development only. Production requires explicit opt-in. */
export const USE_MOCK_DATA = import.meta.env.VITE_USE_MOCK_DATA === 'true' ||
  (import.meta.env.DEV && import.meta.env.VITE_USE_MOCK_DATA !== 'false')

const scenario = new URLSearchParams(window.location.search).get('mockScenario')
let threads: Thread[] = scenario === 'empty' ? [] : structuredClone(mockThreads)
let documents = structuredClone(mockDocuments)
let memories = structuredClone(mockMemories)
let memoryEnabled = true
let autoExtract = false
let signedIn = false

const wait = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms))
const clone = <T>(value: T): T => structuredClone(value)
const summary = ({ messages: _messages, ...rest }: Thread): ThreadSummary => rest
const response = (body: unknown, status = 200): Response => new Response(
  status === 204 ? null : JSON.stringify(body),
  { status, headers: { 'Content-Type': 'application/json' } },
)
const failure = (status: number, message: string): Response => response({ error: { code: 'preview_error', message } }, status)
const id = () => crypto.randomUUID()

function updatedThread(thread: Thread, text: string, messageId?: string | null): Thread {
  let previous = thread.messages
  if (messageId) {
    const index = previous.findIndex((message) => message.id === messageId && message.role === 'user')
    if (index < 0) throw new Error('Message not found')
    previous = previous.slice(0, index)
  }
  const messages: Message[] = [
    ...previous,
    { id: id(), position: previous.length, role: 'user', text, truncated: false },
    { id: id(), position: previous.length + 1, role: 'model', text: mockReply(text), truncated: false },
  ]
  return { ...thread, messages, revision: thread.revision + 1, updated_at: new Date().toISOString() }
}

function saveThread(thread: Thread): void {
  threads = [thread, ...threads.filter((item) => item.id !== thread.id)]
}

function streamThread(thread: Thread, text: string, signal?: AbortSignal | null): Response {
  const updated = updatedThread(thread, text)
  const answer = updated.messages[updated.messages.length - 1].text
  const chunks = answer.match(/[\s\S]{1,28}/g) ?? []
  const encoder = new TextEncoder()
  let timer: number | undefined
  let closed = false
  let index = 0
  let streamController: ReadableStreamDefaultController<Uint8Array>
  const cleanup = () => {
    if (timer !== undefined) window.clearTimeout(timer)
    signal?.removeEventListener('abort', abort)
  }
  const abort = () => {
    if (closed) return
    closed = true
    cleanup()
    streamController.error(new DOMException('Preview request cancelled', 'AbortError'))
  }
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      streamController = controller
      if (signal?.aborted) { abort(); return }
      signal?.addEventListener('abort', abort, { once: true })
      const next = () => {
        if (closed) return
        if (index < chunks.length) {
          controller.enqueue(encoder.encode(`event: token\ndata: ${JSON.stringify({ text: chunks[index++] })}\n\n`))
          timer = window.setTimeout(next, 45)
        } else {
          saveThread(updated)
          controller.enqueue(encoder.encode(`event: done\ndata: ${JSON.stringify({ thread: updated })}\n\n`))
          closed = true
          cleanup()
          controller.close()
        }
      }
      timer = window.setTimeout(next, 300)
    },
    cancel() { closed = true; cleanup() },
  })
  return new Response(stream, { headers: { 'Content-Type': 'text/event-stream' } })
}

/** In-memory adapter implementing the endpoints used by the current UI. */
export async function mockRequest(path: string, options: RequestInit = {}): Promise<Response> {
  await wait(250)
  if (options.signal?.aborted) throw new DOMException('Preview request cancelled', 'AbortError')
  const method = options.method ?? 'GET'
  const body = options.body ? JSON.parse(String(options.body)) as Record<string, unknown> : {}
  if (scenario === 'error' && (path === API_PATHS.chat.model || path === API_PATHS.chat.threads)) {
    return failure(503, 'Simulated service unavailable.')
  }

  if (path === API_PATHS.auth.refresh) return signedIn ? response({ access_token: 'preview-token' }) : failure(401, 'Preview session not active.')
  if (path === API_PATHS.auth.me) return signedIn ? response({ user: mockUser }) : failure(401, 'Preview session not active.')
  if (path === API_PATHS.auth.login) {
    signedIn = true
    return response({ access_token: 'preview-token', user: mockUser })
  }
  if (path === API_PATHS.auth.logout) {
    signedIn = false
    return response(null, 204)
  }
  const accountActions: string[] = [API_PATHS.auth.changePassword, API_PATHS.auth.register, API_PATHS.auth.forgotPassword, API_PATHS.auth.resetPassword, API_PATHS.auth.verifyEmail, API_PATHS.auth.resendVerification]
  if (accountActions.includes(path)) {
    return failure(400, 'Unavailable in preview mode. No account or email was changed.')
  }

  if (!signedIn) return failure(401, 'Sign in to the local preview.')
  if (path === API_PATHS.chat.model) return response(mockModel)
  if (path === API_PATHS.chat.threads) {
    if (method === 'GET') return response({ threads: threads.map(summary) })
    if (method === 'POST') {
      const now = new Date().toISOString()
      const thread: Thread = { id: id(), title: 'New chat', revision: 0, created_at: now, updated_at: now, messages: [] }
      saveThread(thread)
      return response(summary(thread))
    }
  }

  const threadMatch = path.match(/^\/chat\/threads\/([^/]+)(?:\/(turns|stream))?$/)
  if (threadMatch) {
    const thread = threads.find((item) => item.id === decodeURIComponent(threadMatch[1]))
    if (!thread) return failure(404, 'Chat not found.')
    if (method === 'GET' && !threadMatch[2]) return response(clone(thread))
    if (Number(body.revision) !== thread.revision) return failure(409, 'Chat has changed. Reload and try again.')
    if (method === 'PATCH' && !threadMatch[2]) {
      const updated = { ...thread, title: String(body.title), revision: thread.revision + 1, updated_at: new Date().toISOString() }
      saveThread(updated)
      return response(summary(updated))
    }
    if (method === 'POST' && threadMatch[2]) {
      if (threadMatch[2] === 'stream') return streamThread(thread, String(body.text ?? ''), options.signal)
      try {
        const updated = updatedThread(thread, String(body.text ?? ''), body.message_id as string | null)
        saveThread(updated)
        return response(updated)
      } catch { return failure(404, 'Message not found.') }
    }
  }

  if (path === API_PATHS.chat.documents) {
    if (method === 'GET') return response({ documents })
    if (method === 'POST') {
      documents.push({ id: id(), title: String(body.title), content: String(body.content) })
      return response(null, 204)
    }
  }
  if (path.startsWith('/chat/documents/') && method === 'DELETE') {
    const documentId = decodeURIComponent(path.slice('/chat/documents/'.length))
    documents = documents.filter((item) => item.id !== documentId)
    return response(null, 204)
  }
  if (path === API_PATHS.chat.memory) {
    if (method === 'GET') return response({ enabled: memoryEnabled, auto_extract: autoExtract, auto_extract_available: true, memories })
    if (method === 'PUT') {
      memories = [...memories.filter((item) => item.key !== body.key), { key: String(body.key), value: String(body.value) }]
      return response(null, 204)
    }
  }
  if (path === API_PATHS.chat.memorySettings && method === 'PUT') {
    memoryEnabled = Boolean(body.enabled)
    if (!memoryEnabled) { memories = []; autoExtract = false }
    return response(null, 204)
  }
  if (path === API_PATHS.chat.memoryExtraction && method === 'PUT') {
    autoExtract = Boolean(body.enabled)
    return response(null, 204)
  }
  if (path.startsWith('/chat/memory/') && method === 'DELETE') {
    const key = decodeURIComponent(path.slice('/chat/memory/'.length))
    memories = memories.filter((item) => item.key !== key)
    return response(null, 204)
  }
  return failure(404, 'This operation is not available in the local preview.')
}
