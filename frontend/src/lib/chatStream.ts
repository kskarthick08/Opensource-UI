import { fetchEventSource } from '@microsoft/fetch-event-source'
import { useChatStore } from '../stores/chatStore'
import { dropBuffer, flushNow, rekeyBuffer, useStreamStore } from '../stores/streamStore'
import { ROOT, type McpToolCall, type MsgNode } from '../types/chat'
import { dispatchEvent, isTerminal, type SseData } from './dispatch'
import { authHeaders, queryClient } from './queryClient'
import { refreshAccessToken } from './token'

export interface SendRequest {
  threadId: string // "new" creates the thread in the same call
  body: Record<string, unknown> // SendMessageIn (doc 05, 5.5)
  mode: 'send' | 'edit' | 'regenerate'
  parentId: string | null // where the user node attaches (send), or the user node (regenerate)
  content: string
  onThreadCreated?: (threadId: string) => void
}

class FatalError extends Error {
  constructor(
    public status: number,
    public body: { error?: { code?: string; message?: string } } | null,
  ) {
    super(`HTTP ${status}`)
  }
}

const controllers = new Map<string, AbortController>() // key: assistant message id (temp id until message_created)
let tempCounter = 0
const tempId = (p: string) => `tmp-${p}-${Date.now()}-${tempCounter++}`

function blankNode(partial: Partial<MsgNode> & Pick<MsgNode, 'id' | 'threadId' | 'role'>): MsgNode {
  return {
    parentId: null,
    siblingIndex: 0,
    status: 'complete',
    content: '',
    mcpToolCalls: [],
    agentSteps: [],
    citations: [],
    artifacts: [],
    createdAt: new Date().toISOString(),
    optimistic: true,
    ...partial,
  }
}

/** Insert temp user and assistant nodes so the UI reacts before the server answers. */
function optimisticInsert(req: SendRequest): { userId: string | null; asstId: string } {
  const chat = useChatStore.getState()
  if (!chat.tree) chat.loadTree(req.threadId, [], null)
  const tree = useChatStore.getState().tree!
  const threadId = tree.threadId
  // An edit attaches beside the original (its parent may legitimately be null = root). Only "send" falls back to the active leaf.
  const parent = req.mode === 'edit' ? req.parentId : (req.parentId ?? tree.activeLeafId)
  let userId: string | null = null
  let asstParent: string

  if (req.mode === 'regenerate') {
    asstParent = req.parentId as string
  } else {
    userId = tempId('user')
    const sibs = tree.children[(parent ?? ROOT) as string]?.length ?? 0
    chat.upsertNode(
      blankNode({ id: userId, threadId, role: 'user', parentId: parent, content: req.content, siblingIndex: sibs }),
    )
    asstParent = userId
  }
  const asstId = tempId('asst')
  const asstSibs = useChatStore.getState().tree!.children[asstParent]?.length ?? 0
  useChatStore.getState().upsertNode(
    blankNode({ id: asstId, threadId, role: 'assistant', parentId: asstParent, status: 'streaming', siblingIndex: asstSibs }),
  )
  return { userId, asstId }
}

function finalizeStream(id: string): void {
  flushNow(id)
  const st = useStreamStore.getState().streams[id]
  if (st) {
    const status = st.phase === 'error' ? 'error' : st.phase === 'aborted' ? 'aborted' : 'complete'
    useChatStore.getState().commitStream(id, {
      content: st.content,
      thinking: st.thinking || undefined,
      mcpToolCalls: Object.values(st.mcpCalls).map((c): McpToolCall =>
        c.status === 'running' ? { ...c, status: 'error', summary: 'interrupted' } : c,
      ),
      agentSteps: Object.values(st.agentSteps),
      citations: st.citations,
      artifacts: st.artifacts,
      usage: st.usage,
      status: st.phase === 'interrupted' ? 'streaming' : status,
    })
    if (st.phase !== 'interrupted') useStreamStore.getState().clear(id)
  }
  dropBuffer(id)
  void queryClient.invalidateQueries({ queryKey: ['threads'] }) // reorders the sidebar. Messages are not refetched
  if (st?.phase === 'done') {
    // The worker names the thread after the stream closes, so look again shortly (title job, doc 03 3.12).
    for (const ms of [2500, 7000]) setTimeout(() => void queryClient.invalidateQueries({ queryKey: ['threads'] }), ms)
  }
}

function failStream(id: string, error: { code: string; message?: string; retryable: boolean }): void {
  flushNow(id)
  useStreamStore.getState().patch(id, (s) => {
    s.phase = 'error'
    s.error = { code: error.code, message: error.message ?? 'Something went wrong', retryable: error.retryable }
  })
}

function finishAborted(id: string): void {
  flushNow(id)
  useStreamStore.getState().finish(id, 'aborted')
}

export async function sendMessage(req: SendRequest): Promise<void> {
  const { userId: tempUserId, asstId: tempAsst } = optimisticInsert(req)
  const ac = new AbortController()
  controllers.set(tempAsst, ac)
  const tree = useChatStore.getState().tree!
  useStreamStore.getState().init({ messageId: tempAsst, threadId: tree.threadId })

  let realId = tempAsst
  let lastSeq = 0

  const handle = (event: string, data: SseData) => {
    if (typeof data.seq === 'number') {
      if (data.seq <= lastSeq) return // idempotent: drop duplicates
      lastSeq = data.seq
    }
    if (event === 'message_created') {
      const um = data.user_message as { id: string; sibling_index: number }
      const am = data.assistant_message as { id: string; sibling_index: number }
      realId = am.id
      controllers.set(realId, ac)
      controllers.delete(tempAsst)
      rekeyBuffer(tempAsst, realId)
      const chat = useChatStore.getState()
      if (tempUserId) chat.replaceId(tempUserId, um.id, { siblingIndex: um.sibling_index })
      chat.replaceId(tempAsst, realId, { siblingIndex: am.sibling_index })
      const th = data.thread as { id: string; title: string }
      if (req.threadId === 'new') req.onThreadCreated?.(th.id)
      return
    }
    dispatchEvent(realId, event, data)
  }

  const open = () =>
    fetchEventSource(`/api/threads/${req.threadId}/messages/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ ...req.body, mode: req.mode, parent_id: req.parentId, content: req.content }),
      signal: ac.signal,
      openWhenHidden: true, // never re-POST when the tab is hidden
      async onopen(res) {
        if (res.ok && res.headers.get('content-type')?.includes('text/event-stream')) return
        throw new FatalError(res.status, await res.json().catch(() => null))
      },
      onmessage(ev) {
        if (!ev.event) return
        handle(ev.event, JSON.parse(ev.data) as SseData)
      },
      onclose() {
        if (!isTerminal(realId)) throw new Error('stream closed early') // treat as a drop, never auto-retry
      },
      onerror(err) {
        throw err // NEVER auto-retry a POST: recovery is the explicit GET reattach
      },
    })

  try {
    try {
      await open()
    } catch (e) {
      // An expired access token is rejected before anything is created, so one refresh + replay is safe.
      if (e instanceof FatalError && e.status === 401 && !ac.signal.aborted && (await refreshAccessToken())) await open()
      else throw e
    }
  } catch (err) {
    if (ac.signal.aborted) finishAborted(realId)
    else if (err instanceof FatalError) {
      failStream(realId, {
        code: err.body?.error?.code ?? `http_${err.status}`,
        message: err.body?.error?.message,
        retryable: err.status >= 500 || err.status === 429,
      })
    } else if (realId === tempAsst) {
      failStream(realId, { code: 'connection_lost', retryable: true }) // never created server-side: nothing to resume
    } else {
      await reattach(realId, lastSeq, ac, handle)
    }
  } finally {
    finalizeStream(realId)
    controllers.delete(realId)
  }
}

async function reattach(
  id: string,
  lastSeq: number,
  ac: AbortController,
  handle: (event: string, data: SseData) => void,
  attempt = 0,
): Promise<void> {
  if (ac.signal.aborted) return finishAborted(id)
  if (attempt >= 5) return failStream(id, { code: 'connection_lost', retryable: true })
  await new Promise((r) => setTimeout(r, Math.min(1000 * 2 ** attempt, 8000)))
  useStreamStore.getState().patch(id, (s) => {
    s.phase = 'connecting'
  })
  try {
    await fetchEventSource(`/api/messages/${id}/stream?last_event_id=${lastSeq}`, {
      headers: authHeaders(), // GET is idempotent, so retrying is safe here
      signal: ac.signal,
      openWhenHidden: true,
      async onopen(res) {
        if (!res.ok) throw new FatalError(res.status, null)
      },
      onmessage(ev) {
        if (!ev.event) return
        const d = JSON.parse(ev.data) as SseData
        if (typeof d.seq === 'number') lastSeq = Math.max(lastSeq, d.seq)
        handle(ev.event, { ...d, seq: undefined }) // dedupe already handled by lastSeq here
      },
      onerror(err) {
        throw err
      },
    })
    if (!isTerminal(id)) throw new Error('stream closed early')
  } catch (e) {
    if (ac.signal.aborted) return finishAborted(id)
    if (e instanceof FatalError && e.status === 401 && (await refreshAccessToken())) {
      return reattach(id, lastSeq, ac, handle, attempt + 1)
    }
    if (e instanceof FatalError && e.status < 500) return failStream(id, { code: `http_${e.status}`, retryable: false })
    return reattach(id, lastSeq, ac, handle, attempt + 1)
  }
}

/** Answer a tool-approval interrupt and stream the rest of the paused run (doc 03, 3.11). */
export async function resumeRun(messageId: string, value: 'allow' | 'deny'): Promise<void> {
  const live = useStreamStore.getState().streams[messageId]
  if (!live || live.phase !== 'interrupted') return
  const ac = new AbortController()
  controllers.set(messageId, ac)
  useStreamStore.getState().patch(messageId, (s) => {
    s.phase = 'streaming'
    s.interrupt = undefined
  })

  let lastSeq = 0 // the resumed run is a new server-side run: its sequence numbers start again at 1
  const handle = (event: string, data: SseData) => {
    if (typeof data.seq === 'number') {
      if (data.seq <= lastSeq) return
      lastSeq = data.seq
    }
    dispatchEvent(messageId, event, data)
  }

  const open = () =>
    fetchEventSource(`/api/messages/${messageId}/resume`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders() },
      body: JSON.stringify({ value }),
      signal: ac.signal,
      openWhenHidden: true,
      async onopen(res) {
        if (res.ok && res.headers.get('content-type')?.includes('text/event-stream')) return
        throw new FatalError(res.status, await res.json().catch(() => null))
      },
      onmessage(ev) {
        if (!ev.event) return
        handle(ev.event, JSON.parse(ev.data) as SseData)
      },
      onclose() {
        if (!isTerminal(messageId)) throw new Error('stream closed early')
      },
      onerror(err) {
        throw err // a resume is claimed once on the server: never auto-retry the POST
      },
    })

  try {
    try {
      await open()
    } catch (e) {
      // A 401 is rejected before the pause is claimed, so one refresh + replay is safe.
      if (e instanceof FatalError && e.status === 401 && !ac.signal.aborted && (await refreshAccessToken())) await open()
      else throw e
    }
  } catch (err) {
    if (ac.signal.aborted) finishAborted(messageId)
    else if (err instanceof FatalError) {
      failStream(messageId, {
        code: err.body?.error?.code ?? `http_${err.status}`,
        message: err.body?.error?.message,
        retryable: false,
      })
    } else {
      await reattach(messageId, lastSeq, ac, handle)
    }
  } finally {
    finalizeStream(messageId)
    controllers.delete(messageId)
  }
}

/** Stop: tell the server explicitly (a bare disconnect only starts a grace timer), then stop reading at once. */
export function stopStream(messageId: string): void {
  void fetch(`/api/messages/${messageId}/cancel`, { method: 'POST', keepalive: true, headers: authHeaders() }).catch(
    () => undefined,
  )
  controllers.get(messageId)?.abort()
}

/** Logout, token refresh and thread deletion abort every live stream. */
export function abortAll(): void {
  for (const ac of controllers.values()) ac.abort()
  controllers.clear()
}
