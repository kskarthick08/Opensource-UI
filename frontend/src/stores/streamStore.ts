import { create } from 'zustand'
import { immer } from 'zustand/middleware/immer'
import type { StreamPhase, StreamState } from '../types/chat'

interface StreamStore {
  streams: Record<string, StreamState>
  init(s: Pick<StreamState, 'messageId' | 'threadId'>): void
  rekey(oldId: string, newId: string): void
  flushText(id: string, dContent: string, dThinking: string): void
  patch(id: string, fn: (s: StreamState) => void): void
  finish(id: string, phase: StreamPhase): void
  clear(id: string): void
}

export const useStreamStore = create<StreamStore>()(
  immer((set) => ({
    streams: {},
    init({ messageId, threadId }) {
      set((s) => {
        s.streams[messageId] = {
          messageId,
          threadId,
          phase: 'connecting',
          content: '',
          thinking: '',
          mcpCalls: {},
          agentSteps: {},
          citations: [],
          artifacts: [],
          lastSeq: 0,
        }
      })
    },
    rekey(oldId, newId) {
      set((s) => {
        const cur = s.streams[oldId]
        if (!cur) return
        delete s.streams[oldId]
        s.streams[newId] = { ...cur, messageId: newId }
      })
    },
    flushText(id, dContent, dThinking) {
      set((s) => {
        const st = s.streams[id]
        if (!st) return
        st.content += dContent
        st.thinking += dThinking
        if (st.phase === 'connecting') st.phase = 'streaming'
      })
    },
    patch(id, fn) {
      set((s) => {
        const st = s.streams[id]
        if (st) fn(st)
      })
    },
    finish(id, phase) {
      set((s) => {
        const st = s.streams[id]
        if (st) st.phase = phase
      })
    },
    clear(id) {
      set((s) => {
        delete s.streams[id]
      })
    },
  })),
)

// ---- stage 1: mutable buffers outside React ---------------------------------
interface Buf {
  c: string
  t: string
  raf: number
}
const buf = new Map<string, Buf>()

// Resolved at call time, so a late-installed or replaced rAF (tests, polyfills) is honoured.
function raf(cb: () => void): number {
  return typeof requestAnimationFrame === 'function'
    ? requestAnimationFrame(cb)
    : (setTimeout(cb, 16) as unknown as number)
}
function caf(h: number): void {
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(h)
  else clearTimeout(h)
}

/** Append a delta to the buffer. At most one store update per animation frame (stage 2). */
export function pushDelta(id: string, kind: 'token' | 'thinking', text: string): void {
  let b = buf.get(id)
  if (!b) buf.set(id, (b = { c: '', t: '', raf: 0 }))
  if (kind === 'token') b.c += text
  else b.t += text
  if (!b.raf) {
    b.raf = raf(() => {
      const cur = buf.get(id)
      if (!cur) return
      cur.raf = 0
      const { c, t } = cur
      cur.c = cur.t = ''
      if (c || t) useStreamStore.getState().flushText(id, c, t)
    })
  }
}

/** Call before reading final text (done, error, abort) so no tail is left in the buffer. */
export function flushNow(id: string): void {
  const b = buf.get(id)
  if (!b) return
  if (b.raf) caf(b.raf)
  const { c, t } = b
  buf.delete(id)
  if (c || t) useStreamStore.getState().flushText(id, c, t)
}

/** Move a pending buffer to a new id (temp id -> real id on message_created). */
export function rekeyBuffer(oldId: string, newId: string): void {
  flushNow(oldId)
  useStreamStore.getState().rekey(oldId, newId)
}

export function dropBuffer(id: string): void {
  const b = buf.get(id)
  if (b?.raf) caf(b.raf)
  buf.delete(id)
}
